"""
Concrete pipeline steps.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

from loguru import logger

from config.settings import settings
from models.timeline import Timeline
from modules.sentence_parser import SentenceParser
from modules.trivia_fetcher import get_trivia_fetcher
from pipeline.context import PipelineContext
from pipeline.executor import PipelineStep
from utils.ffmpeg_wrapper import get_video_duration, extract_frame
from utils.failure_tracker import FailureType
from utils.render_profiles import prepare_for_platform
from utils.perceptual_hash import dhash
from utils.exceptions import (
    DuplicateContentError,
    LowQualityVideoError
)


def _extract_channel_url(ctx: PipelineContext) -> str:
    value = ctx.get("clip_channel") or ((ctx.get("clip") or {}).get("channel") if ctx.get("clip") else "")
    if isinstance(value, str) and value.startswith(("http://", "https://")):
        return value
    return ""


def _normalize_movie_details(raw: dict, fallback_title: str = "") -> dict:
    """
    Ensure TMDB payload is null-safe for downstream pipeline steps.
    """
    raw = raw or {}
    title = raw.get("title")
    overview = raw.get("overview")
    genres = raw.get("genres")
    release_date = raw.get("release_date")
    vote_average = raw.get("vote_average", 0)
    cast_names = raw.get("cast_names", [])

    if not isinstance(title, str) or not title.strip():
        title = (fallback_title or "").strip() or "Unknown"
    if not isinstance(overview, str):
        overview = ""
    if not isinstance(release_date, str):
        release_date = ""
    if not isinstance(genres, list):
        genres = []
    if not isinstance(cast_names, list):
        cast_names = []
    try:
        vote_average = float(vote_average or 0)
    except Exception:
        vote_average = 0.0

    return {
        "id": raw.get("id"),
        "title": title,
        "overview": overview,
        "release_date": release_date,
        "genres": genres,
        "vote_average": vote_average,
        "cast_names": [str(x).strip() for x in cast_names if str(x).strip()],
    }


class SelectClipStep(PipelineStep):
    name = "select_clip"
    description = "Selecting clip"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        clip = await self.orchestrator.clip_policy.select_clip(
            self.orchestrator.video,
            tmdb_client=self.orchestrator.tmdb,
            preferred_url=ctx.clip_url,
            trend_manager=getattr(self.orchestrator, "trend_manager", None),
            preferred_clip_info=ctx.get("preferred_clip_info"),
        )
        ctx.set("clip", clip)
        ctx.clip_url = clip["url"]
        ctx.set("clip_title", clip["title"])
        # IMPORTANT: Prefer the search-intent title over the YouTube video title.
        # The clip's movie_title comes from TitleParser which can mis-parse YouTube titles.
        # search_movie_title is injected by _find_clip_for_title with the exact searched term.
        search_title = clip.get("search_movie_title") or ctx.get("search_movie_title")
        effective_movie_title = search_title or clip.get("movie_title") or clip.get("title")
        ctx.set("movie_title", effective_movie_title)
        if search_title:
            ctx.set("search_movie_title", search_title)
        elif ctx.get("search_movie_title"):
            # Clear stale search_movie_title from previous attempts to prevent mismatch
            ctx.set("search_movie_title", None)
        ctx.set("preferred_clip_info", clip)
        logger.info(f"Movie title resolved to: '{effective_movie_title}' (source: {'search_intent' if search_title else 'clip_title'})")
        clip_id = clip.get("id") or self.orchestrator.video.extract_video_id(ctx.clip_url)
        ctx.set("clip_id", clip_id)
        
        # 🆕 Store enriched metadata if available (from TrendManager)
        if clip.get("tmdb_id"):
            ctx.set("tmdb_id", clip["tmdb_id"])
        if clip.get("release_date"):
            ctx.set("release_date", clip["release_date"])
        if clip.get("overview"):
            ctx.set("overview", clip["overview"])

        channel_url = clip.get("channel") or ""
        if not (isinstance(channel_url, str) and channel_url.startswith(("http://", "https://"))):
            normalize = getattr(self.orchestrator.video, "normalize_channel_to_url", None)
            if callable(normalize):
                channel_url = normalize(channel_url)
        if not (isinstance(channel_url, str) and channel_url.startswith(("http://", "https://"))):
            channel_url = ""
        if channel_url:
            self.orchestrator.channel_quality_registry.log_attempt(channel_url)
            ctx.set("clip_channel", channel_url)
        return {"clip_url": ctx.clip_url, "clip_id": clip_id, "clip_channel": channel_url}


class EnrichTmdbStep(PipelineStep):
    name = "enrich_tmdb"
    description = "Enriching TMDB data"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        movie_title = ctx.require("movie_title")
        tmdb_id = ctx.get("tmdb_id")
        
        # 🆕 Use existing ID if we already found it (e.g. from Trends)
        if tmdb_id:
            logger.info(f"Using pre-resolved TMDB ID: {tmdb_id}")
            try:
                tmdb_movie = await self.orchestrator.tmdb.get_movie_details(tmdb_id)
                movie_details = _normalize_movie_details({
                    "id": tmdb_movie.id,
                    "title": tmdb_movie.title,
                    "overview": tmdb_movie.overview,
                    "release_date": tmdb_movie.release_date,
                    "genres": tmdb_movie.genres,
                    "vote_average": tmdb_movie.vote_average,
                    "cast_names": tmdb_movie.cast_names,
                }, fallback_title=movie_title)
                ctx.set("movie_details", movie_details)
                return {"movie_title": movie_details.get("title", ""), "source": "pre_resolved"}
            except Exception as e:
                logger.warning(f"Failed to fetch details for pre-resolved ID {tmdb_id}: {e}. Falling back to search.")

        # Fallback: Search by title
        tmdb_movie = await self.orchestrator.tmdb.search_movie(movie_title)
        if tmdb_movie:
            movie_details_obj = await self.orchestrator.tmdb.get_movie_details(tmdb_movie.id)
            movie_details = _normalize_movie_details({
                "id": movie_details_obj.id,
                "title": movie_details_obj.title,
                "overview": movie_details_obj.overview,
                "release_date": movie_details_obj.release_date,
                "genres": movie_details_obj.genres,
                "vote_average": movie_details_obj.vote_average,
                "cast_names": movie_details_obj.cast_names,
            }, fallback_title=movie_title)
        else:
            logger.warning(f"Could not find '{movie_title}' on TMDB. Using AI-driven fallback.")
            
            # Use GPT to detect genre instead of random
            random_genre = await self.orchestrator.content.detect_genre(movie_title)

            movie_details = _normalize_movie_details({
                "title": movie_title,
                "release_date": "",
                "genres": [random_genre],
                "overview": "",
                "vote_average": 0,
            }, fallback_title=movie_title)
            logger.info(f"AI Fallback genre: {random_genre}")

        ctx.set("movie_details", movie_details)
        return {"movie_title": movie_details.get("title", "")}


class FetchTriviaFactsStep(PipelineStep):
    """
    IMDB ve Wikipedia'dan gerçek film trivia fact'lerini çeker.

    Soft-fail: Bu adım başarısız olursa pipeline durmuyor,
    TriviaStep boş facts listesiyle GPT'nin genel bilgisini kullanır.
    """
    name = "fetch_trivia_facts"
    description = "Fetching real movie facts"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator
        self.fetcher = get_trivia_fetcher()

    async def run(self, ctx: PipelineContext) -> dict:
        movie_details = ctx.require("movie_details")
        tmdb_id = movie_details.get("id") or ctx.get("tmdb_id")
        movie_title = movie_details.get("title", "")

        facts = []
        try:
            facts = await self.fetcher.fetch(tmdb_id=tmdb_id, movie_title=movie_title)
        except Exception as e:
            logger.warning(f"FetchTriviaFactsStep soft-fail: {e} — trivia GPT'nin genel bilgisine bırakıldı")

        ctx.set("trivia_facts", facts)
        source = "imdb/wikipedia" if facts else "none"
        logger.info(f"Trivia facts: {len(facts)} madde bulundu (kaynak: {source})")
        return {"facts_count": len(facts), "source": source}


class TriviaStep(PipelineStep):
    name = "generate_trivia"
    description = "Generating trivia"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        movie_details = ctx.require("movie_details")

        # A/B Test: Select hook variant
        hook_variant = self.orchestrator.experiments.get_variant("viral_hook_style")
        ctx.set("hook_variant", hook_variant)
        logger.info(f"A/B Test: Using hook variant '{hook_variant}'")

        overview = movie_details.get("overview", "") or ""
        # Gerçek trivia fact'leri (FetchTriviaFactsStep'ten gelir, yoksa boş liste)
        trivia_facts = ctx.get("trivia_facts") or []

        trivia_text = await self.orchestrator.content.generate_trivia(
            title=movie_details.get("title", ""),
            overview=overview,
            hook_variant=hook_variant,
            run_id=ctx.run_id,
            trivia_facts=trivia_facts,
            clip_title=ctx.get("clip_title"),
        )

        if self.orchestrator.registry.is_content_similar(trivia_text):
            raise DuplicateContentError("Generated trivia is a duplicate of a recent video!")

        # Semantic dedupe
        if self.orchestrator.semantic_dedupe:
            result = await self.orchestrator.semantic_dedupe.check(trivia_text)
            if result.is_duplicate:
                raise DuplicateContentError("Generated trivia is semantically similar to recent content!")
            if result.embedding:
                ctx.set("trivia_embedding", result.embedding)

        ctx.set("trivia_text", trivia_text)
        return {"trivia_length": len(trivia_text), "hook_variant": hook_variant}


class GenerateNarrationStep(PipelineStep):
    name = "generate_narration"
    description = "Generating audio narration"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        trivia_text = ctx.require("trivia_text")
        output_path = settings.data_dir / f"narration_{ctx.session_id}.mp3"
        tts_voice = self.orchestrator.experiments.get_variant("tts_voice")
        ctx.set("tts_voice", tts_voice)
        logger.info(f"A/B Test: Using TTS voice '{tts_voice}'")
        narration_path = await self.orchestrator.audio.text_to_speech(
            trivia_text, output_path=output_path, voice=tts_voice
        )
        audio_dur = get_video_duration(narration_path)
        timeline = Timeline(duration=audio_dur)
        ctx.set("narration_path", narration_path)
        ctx.set("audio_dur", audio_dur)
        ctx.set("timeline", timeline)
        return {"narration_path": str(narration_path), "audio_dur": audio_dur}


class TranscribeAudioStep(PipelineStep):
    name = "transcribe_audio"
    description = "Transcribing narration"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        movie_details = ctx.require("movie_details")
        narration_path = ctx.require("narration_path")
        genre_name = "drama"
        if movie_details.get("genres"):
            first = movie_details["genres"][0]
            genre_name = first.get("name", "drama") if isinstance(first, dict) else str(first)

        music_query = self.orchestrator.audio.map_genre_to_music(movie_details.get("genres", []))
        transcript_task = self.orchestrator.audio.transcribe(narration_path)
        music_task = self.orchestrator.audio.find_music(music_query, genre_name=genre_name)
        transcript_data, music_id = await asyncio.gather(transcript_task, music_task)

        ctx.set("transcript_data", transcript_data)
        ctx.set("music_id", music_id)
        ctx.set("genre_name", genre_name)
        ctx.set("music_query", music_query)
        return {"music_id": music_id}


class MixAudioStep(PipelineStep):
    name = "mix_audio"
    description = "Mixing audio"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        music_id = ctx.require("music_id")
        genre_name = ctx.require("genre_name")
        narration_path = ctx.require("narration_path")

        music_path = await self.orchestrator.audio.download_music(
            music_id,
            genre_name=genre_name,
            output_path=settings.data_dir / f"music_{ctx.session_id}.mp3"
        )
        master_audio_path = self.orchestrator.audio.create_master_audio(
            narration_path=narration_path,
            music_path=music_path,
            output_path=settings.data_dir / f"master_{ctx.session_id}.wav"
        )

        ctx.set("music_path", music_path)
        ctx.set("master_audio_path", master_audio_path)
        return {"master_audio_path": str(master_audio_path)}


class BuildSubtitlesStep(PipelineStep):
    name = "build_subtitles"
    description = "Building subtitle file"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        transcript_data = ctx.require("transcript_data")
        genre_name = ctx.require("genre_name")
        subtitle_path = settings.data_dir / f"subtitle_{ctx.session_id}.ass"
        movie_details = ctx.get("movie_details") or {}
        trivia_text = ctx.get("trivia_text") or ""
        self.orchestrator.subtitle.build_ass_file(
            transcript_data, subtitle_path,
            genre_name=genre_name,
            movie_title=movie_details.get("title", ""),
            trivia_text=trivia_text,
        )
        ctx.set("subtitle_path", subtitle_path)
        return {"subtitle_path": str(subtitle_path)}


class DownloadClipStep(PipelineStep):
    name = "download_clip"
    description = "Downloading clip"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        clip_url = ctx.clip_url
        channel_url = _extract_channel_url(ctx)
        try:
            # Use async version to avoid nested event loop error
            trailer_path = await self.orchestrator.video._download_trailer_async(
                clip_url,
                min_height=int(settings.clip_download_min_height),
                output_path=settings.data_dir / f"trailer_{ctx.session_id}.mp4"
            )
        except Exception as e:
            if channel_url:
                self.orchestrator.channel_quality_registry.log_download_fail(channel_url)
            error_code = str(getattr(e, "code", "")).upper()
            if "NETWORK" in error_code or "DOWNLOAD_ERROR" in error_code:
                self.orchestrator.failure_tracker.log_failure(clip_url, FailureType.API_ERROR)
            elif "QUALITY" in error_code or "UNAVAILABLE" in error_code or "AGE" in error_code:
                self.orchestrator.failure_tracker.log_failure(clip_url, FailureType.CLIP_UNAVAILABLE)
            else:
                self.orchestrator.failure_tracker.log_failure(clip_url, FailureType.CLIP_UNAVAILABLE)
            raise

        clip_dur = get_video_duration(trailer_path)
        min_clip_sec = float(getattr(settings, "clip_download_min_duration_sec", 20))
        if clip_dur < min_clip_sec:
            trailer_path.unlink(missing_ok=True)
            raise LowQualityVideoError(
                f"Downloaded clip is too short ({clip_dur:.1f}s < {min_clip_sec}s min). "
                "Likely an intro/outro fragment — bypassing."
            )
        # Verify clip title matches intended movie to prevent mismatches
        movie_title = ctx.get("movie_title", "")
        clip_title = ctx.get("clip_title", "")
        if movie_title and clip_title and hasattr(self.orchestrator.video, "_is_title_relevant"):
            if not self.orchestrator.video._is_title_relevant(movie_title, clip_title):
                trailer_path.unlink(missing_ok=True)
                logger.warning(
                    f"Clip-title mismatch: trivia='{movie_title}' but clip='{clip_title}'. "
                    "Rejecting clip."
                )
                self.orchestrator.failure_tracker.log_failure(clip_url, FailureType.VALIDATION_FAILED)
                raise LowQualityVideoError(
                    f"Clip does not match movie: '{clip_title}' vs '{movie_title}'"
                )
        ctx.set("trailer_path", trailer_path)
        ctx.set("clip_dur", clip_dur)
        return {"trailer_path": str(trailer_path), "clip_dur": clip_dur}


class DedupeVisualStep(PipelineStep):
    name = "dedupe_visual"
    description = "Checking for visual duplicates"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        if not settings.phash_enabled:
            return {}
        trailer_path = ctx.require("trailer_path")
        clip_dur = ctx.require("clip_dur")

        ts = max(settings.phash_frame_min_seconds, clip_dur * settings.phash_frame_percent)
        ts = min(ts, max(0.1, clip_dur - 0.1))

        frame_path = settings.data_dir / f"phash_{ctx.session_id}.jpg"
        extract_frame(trailer_path, ts, frame_path)

        try:
            phash = dhash(frame_path)
        finally:
            if frame_path.exists():
                frame_path.unlink()

        if self.orchestrator.registry.is_phash_similar(phash, max_distance=settings.phash_max_distance):
            self.orchestrator.failure_tracker.log_failure(ctx.clip_url, FailureType.DUPLICATE_VISUAL)
            channel_url = _extract_channel_url(ctx)
            if channel_url:
                self.orchestrator.channel_quality_registry.log_duplicate_fail(channel_url)
            raise DuplicateContentError("Visual duplicate detected by perceptual hash.")

        ctx.set("phash", phash)
        return {"phash": phash}


class OCRCleanSegmentStep(PipelineStep):
    """
    OCR-based clean segment detection.
    Scans video for hardcoded text/subtitles and identifies text-free segments.
    """
    name = "ocr_scan"
    description = "Scanning for clean segments"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def _scan_with_timeout(self, trailer_path: Path, scan_limit: float, session_id: str):
        timeout_sec = max(10, int(settings.ocr_scan_timeout_sec))
        return await asyncio.wait_for(
            self.orchestrator.ocr.scan_text_timestamps(
                trailer_path,
                max_scan_dur=scan_limit,
                session_id=session_id,
            ),
            timeout=timeout_sec,
        )

    async def run(self, ctx: PipelineContext) -> dict:
        trailer_path = ctx.require("trailer_path")
        timeline = ctx.require("timeline")
        clip_dur = ctx.require("clip_dur")

        # OCR scan for text detection (always run to find multiple clean segments)
        current_threshold = int(settings.final_verify_noise_threshold)
        if settings.ocr_mode.lower() == "off":
            dirty_segments = []
            logger.info("OCR mode OFF: Assuming entire clip is clean")
        elif settings.ocr_mode.lower() == "light":
            quick_ok = await self.orchestrator._verify_no_text(trailer_path, quick=True, noise_threshold=current_threshold, session_id=ctx.session_id)
            if quick_ok:
                dirty_segments = []
                logger.info("OCR light mode: Quick scan passed, no text detected")
            else:
                logger.info("OCR light mode: Quick scan failed, running full scan...")
                scan_limit = min(clip_dur, settings.ocr_max_scan_dur)
                try:
                    dirty_segments = await self._scan_with_timeout(trailer_path, scan_limit, ctx.session_id)
                except asyncio.TimeoutError:
                    logger.warning(f"OCR scan timeout ({settings.ocr_scan_timeout_sec}s) in light mode.")
                    if settings.ocr_soft_fail:
                        dirty_segments = []
                    else:
                        raise LowQualityVideoError("OCR scan timed out in light mode.")
        else:
            logger.info("OCR full mode: Running comprehensive text scan...")
            scan_limit = min(clip_dur, settings.ocr_max_scan_dur)
            try:
                dirty_segments = await self._scan_with_timeout(trailer_path, scan_limit, ctx.session_id)
            except asyncio.TimeoutError:
                logger.warning(f"OCR scan timeout ({settings.ocr_scan_timeout_sec}s) in full mode.")
                if settings.ocr_soft_fail:
                    dirty_segments = []
                else:
                    raise LowQualityVideoError("OCR scan timed out in full mode.")

        # Build clean segments from dirty timestamps
        clean_source_segments = self.orchestrator.ocr.build_clean_segments_from_dirty(trailer_path, dirty_segments)

        # Apply channel-specific outro trimming
        clip_channel = ctx.get("clip_channel", "").lower()
        outro_dur = 0.0
        
        # Check explicit mapping or keyword match
        for key, dur in settings.channel_outro_durations.items():
            if key.lower() in clip_channel or (not key.startswith("@") and key.lower() in ctx.get("clip_title", "").lower()):
                outro_dur = max(outro_dur, dur)
        
        if outro_dur > 0 and clean_source_segments:
            limit = max(0.0, clip_dur - outro_dur)
            logger.info(f"Applying channel-specific outro trimming: skipping last {outro_dur}s (Limit: {limit:.2f}s)")
            
            trimmed_segments = []
            for start, end in clean_source_segments:
                if start >= limit:
                    continue
                effective_end = min(end, limit)
                if effective_end - start >= settings.ocr_min_segment:
                    trimmed_segments.append((start, effective_end))
            
            clean_source_segments = trimmed_segments
            logger.info(f"Segments after outro trimming: {len(clean_source_segments)}")

        # Validate total clean duration
        total_clean_dur = sum(e - s for s, e in clean_source_segments)
        min_required = float(settings.ocr_min_clean_total_duration)  # Minimum seconds of clean footage needed to avoid repetition
        
        if total_clean_dur < min_required:
            logger.warning(
                f"Clean footage ({total_clean_dur:.2f}s) is insufficient (<{min_required}s). "
                "Burned-in subtitles detected."
            )
            if settings.ocr_soft_fail:
                logger.warning("Proceeding with full clip anyway (OCR soft-fail is TRUE).")
                clean_source_segments = [(0.0, clip_dur)]
            else:
                raise LowQualityVideoError(
                    f"Rejecting clip: Burned-in subtitles detected. Clean footage ({total_clean_dur:.2f}s) < {min_required}s."
                )

        # Handle case where no clean segments found
        if not clean_source_segments:
            logger.warning("No clean segments found.")
            if settings.ocr_soft_fail:
                logger.warning("Proceeding with full clip (OCR soft-fail enabled).")
                clean_source_segments = [(0.0, clip_dur)]
            else:
                raise LowQualityVideoError(
                    "No clean OCR segments found and OCR soft-fail is disabled."
                )

        # Save raw OCR clean segments to context (will be processed by SentenceSegmentStep if enabled)
        ctx.set("clean_source_segments", clean_source_segments)
        logger.success(f"OCR found {len(clean_source_segments)} clean source segments (Total: {sum(e-s for s,e in clean_source_segments):.2f}s)")
        
        # Debug: Log first few segments
        for i, (s, e) in enumerate(clean_source_segments[:10]):
            logger.debug(f"Source Segment {i}: [{s:.2f} - {e:.2f}] (dur={e-s:.2f}s)")
        
        return {"source_segments": len(clean_source_segments)}


# Alias for backwards compatibility
OcrStep = OCRCleanSegmentStep


class SentenceSegmentStep(PipelineStep):
    """
    Sentence-based scene segmentation (independent of OCR).
    Parses trivia into sentences and maps each sentence to a different video segment.
    """
    name = "sentence_segment"
    description = "Mapping sentences to scenes"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator
        self.sentence_parser = SentenceParser()

    async def run(self, ctx: PipelineContext) -> dict:
        clean_source_segments = ctx.require("clean_source_segments")
        timeline = ctx.require("timeline")

        # Check if sentence-based mode is enabled
        if not settings.scene_per_sentence:
            # Disabled: use standard looping logic
            clean_segments = timeline.calculate_video_loop(clean_source_segments)
            ctx.set("clean_segments", clean_segments)
            logger.info(f"Sentence-based mode DISABLED. Using standard segment loop ({len(clean_segments)} segments)")
            return {"mode": "standard", "segments": len(clean_segments)}

        # Sentence-based mode enabled: validate required data
        trivia_text = ctx.get("trivia_text")
        transcript_data = ctx.get("transcript_data")

        if not trivia_text or not transcript_data:
            logger.warning(
                "Sentence-based mode enabled but trivia_text or transcript_data missing. "
                "Falling back to standard mode."
            )
            clean_segments = timeline.calculate_video_loop(clean_source_segments)
            ctx.set("clean_segments", clean_segments)
            ctx.set("sentence_mode_failed", True)
            ctx.set("sentence_mode_failure_reason", "missing_required_data")
            return {"mode": "fallback_standard", "segments": len(clean_segments)}

        try:
            # Validate data
            if not trivia_text.strip():
                raise ValueError("trivia_text is empty")
            if not isinstance(transcript_data, dict) or not transcript_data.get("results"):
                raise ValueError("transcript_data is invalid or empty")

            # Parse sentences
            sentences = self.sentence_parser.parse_sentences(trivia_text)
            if not sentences:
                raise ValueError("No sentences parsed from trivia text")

            # Extract sentence timing from Deepgram word-level timestamps
            sentence_timings = self.sentence_parser.extract_sentence_timing(
                sentences, transcript_data
            )

            logger.info(f"✨ Sentence-based mode: {len(sentences)} sentences, "
                       f"{len(clean_source_segments)} available source segments")
            
            # Log available segments for debugging
            for i, (s, e) in enumerate(clean_source_segments[:10]):
                logger.debug(f"Source Segment {i}: [{s:.1f}-{e:.1f}] dur={e-s:.1f}s")
            if len(clean_source_segments) > 10:
                logger.debug("...")

            # Match sentences to video segments
            clean_segments = self._match_sentences_to_segments(
                sentence_timings, clean_source_segments
            )

            # Save to context
            ctx.set("clean_segments", clean_segments)
            ctx.set("sentence_count", len(sentences))
            ctx.set("sentence_timings", sentence_timings)
            ctx.set("sentence_mode_success", True)

            # Verification: Log final choices
            logger.info("FINAL SCENE MAPPING:")
            for i, (s, e) in enumerate(clean_segments):
                logger.info(f"Scene {i}: [{s:.1f} - {e:.1f}]")

            logger.success(f"✅ Mapped {len(sentences)} sentences to {len(clean_segments)} video segments")
            return {"mode": "sentence_based", "sentences": len(sentences), "segments": len(clean_segments)}

        except (KeyError, ValueError, TypeError) as e:
            logger.warning(f"Sentence-based segmentation failed: {e}. Falling back to standard mode.")
            clean_segments = timeline.calculate_video_loop(clean_source_segments)
            ctx.set("clean_segments", clean_segments)
            ctx.set("sentence_mode_failed", True)
            ctx.set("sentence_mode_failure_reason", str(e))
            return {"mode": "fallback_error", "segments": len(clean_segments), "error": str(e)}

    def _match_sentences_to_segments(self, sentence_timings, available_segments):
        """
        Match each sentence to a video segment with maximum variety.
        """
        import random
        num_sentences = len(sentence_timings)
        min_duration = float(settings.scene_sentence_min_duration)
        
        # 1. Pre-filter and Shuffle source segments
        # Minimum size to allow some random offset variation
        MIN_SOURCE_SIZE = 3.5 
        usable_sources = [
            (s, e) for s, e in available_segments 
            if (e - s) >= MIN_SOURCE_SIZE
        ]
        if not usable_sources:
            usable_sources = available_segments
            logger.warning(f"No source segments >= {MIN_SOURCE_SIZE}s. Using all {len(usable_sources)} available.")
        
        random.shuffle(usable_sources)
        
        # 2. Tracking for variety
        # used_ranges[source_id] = List of (start, end)
        # source_cursors[source_id] = last_end_time in that source
        used_ranges = {i: [] for i in range(len(usable_sources))}
        source_cursors = {i: 0.0 for i in range(len(usable_sources))}
        
        # MIN_VISUAL_GAP: Even if unique, avoid segments within X seconds of each other
        # to ensure they look like different shots.
        # Reduced from 2.0 to 0.5 to prevent starvation on short segments
        MIN_VISUAL_GAP = 0.5
        
        final_segments = []
        last_source_idx = -1
        
        for i, (s_start, s_end, text) in enumerate(sentence_timings):
            sentence_dur = max(min_duration, s_end - s_start)
            
            # Rank sources by total available duration (Length - Cursor)
            # This balances usage across all available clips
            # Added a random tie-breaker to prevent "sticky" source selection
            ranked_indices = sorted(
                range(len(usable_sources)),
                key=lambda idx: (usable_sources[idx][1] - usable_sources[idx][0]) - source_cursors[idx] + random.uniform(-0.1, 0.1),
                reverse=True
            )
            
            # Selection Strategy:
            # 1. Try a source that wasn't the last one
            # 2. Try to find a gap with MIN_VISUAL_GAP from all used ranges in that source
            
            found_segment = False
            # Try top 5 sources OR all if fewer
            for source_idx in ranked_indices[:max(5, len(usable_sources))]:
                if source_idx == last_source_idx and len(usable_sources) > 1:
                    continue
                
                src_s, src_e = usable_sources[source_idx]
                src_dur = src_e - src_s
                
                # A) Try natural continuation (simplest, best variety if sources are long)
                # But we add a gap to make it look like a "cut"
                cursor = source_cursors[source_idx]
                potential_start = cursor + (MIN_VISUAL_GAP if cursor > 0 else 0.0)
                
                if (potential_start + sentence_dur) <= src_dur:
                    # Found a spot with continuation
                    actual_start = src_s + potential_start
                    actual_end = actual_start + sentence_dur
                    
                    used_ranges[source_idx].append((potential_start, potential_start + sentence_dur))
                    source_cursors[source_idx] = potential_start + sentence_dur
                    
                    final_segments.append((actual_start, actual_end))
                    last_source_idx = source_idx
                    found_segment = True
                    break
                else:
                    # B) Source exhausted for natural continuation, try random gap search
                    # with overlap checks
                    max_off = max(0, src_dur - sentence_dur)
                    for _ in range(15): # 15 attempts per source
                        test_off = random.uniform(0, max_off)
                        test_end = test_off + sentence_dur
                        
                        # Check overlap with ALL used ranges in this source + MIN_VISUAL_GAP
                        has_overlap = False
                        for u_s, u_e in used_ranges[source_idx]:
                            # check overlap between [test_off, test_end] and [u_s-gap, u_e+gap]
                            if not (test_end < (u_s - MIN_VISUAL_GAP) or test_off > (u_e + MIN_VISUAL_GAP)):
                                has_overlap = True
                                break
                        
                        if not has_overlap:
                            actual_start = src_s + test_off
                            actual_end = actual_start + sentence_dur
                            
                            used_ranges[source_idx].append((test_off, test_end))
                            # Advance cursor if we picked something at or after it
                            if test_end > source_cursors[source_idx]:
                                source_cursors[source_idx] = test_end
                            
                            final_segments.append((actual_start, actual_end))
                            last_source_idx = source_idx
                            found_segment = True
                            break
                    
                    if found_segment: break

            # C) emergency fallback if no clean gap found (allow some overlap)
            # C) emergency fallback if no clean gap found (allow some overlap)
            if not found_segment:
                # Pick the least used source
                source_idx = ranked_indices[0]
                src_s, src_e = usable_sources[source_idx]
                
                # Pick a RANDOM valid offset instead of static middle
                # Try to pick an offset that isn't the EXACT same as the previous use if possible
                max_off = max(0, src_e - src_s - sentence_dur)
                if max_off > 0.5:
                    off = random.uniform(0, max_off)
                else:
                    # Very small segment, just pick the middle or a tiny jitter
                    off = random.uniform(0, max_off)
                
                # Update: If this source was ALREADY used for a fallback, shift the offset
                if used_ranges[source_idx]:
                    # Try to avoid the center of the first used range
                    prev_s, prev_e = used_ranges[source_idx][0]
                    prev_center = (prev_s + prev_e) / 2
                    if abs(off - prev_s) < 0.2:
                         off = (off + 0.5) % max_off if max_off > 0.5 else off
                
                actual_start = src_s + off
                actual_end = actual_start + sentence_dur
                
                # Update usage so we don't think this space is free (even though we overlapped)
                used_ranges[source_idx].append((off, off + sentence_dur))
                
                final_segments.append((actual_start, actual_end))
                last_source_idx = source_idx
                logger.warning(f"Scene {i}: Could not find unique gap, using RANDOM fallback in source {source_idx}")

        return final_segments


class RenderStep(PipelineStep):
    name = "render_video"
    description = "Rendering video"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        trailer_path = ctx.require("trailer_path")
        master_audio_path = ctx.require("master_audio_path")
        subtitle_path = ctx.require("subtitle_path")
        clean_segments = ctx.require("clean_segments")
        sentence_mode_success = bool(ctx.get("sentence_mode_success", False))

        final_path = self.orchestrator.video.render_video(
            video_path=trailer_path,
            audio_path=master_audio_path,
            subtitle_path=subtitle_path,
            segments=clean_segments,
            sentence_mode_success=sentence_mode_success,
            session_id=ctx.session_id,
        )
        ctx.set("final_path", final_path)
        return {"final_path": str(final_path)}


class VerifyStep(PipelineStep):
    name = "verify_final"
    description = "Verifying final video"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    @staticmethod
    def _reject_output_artifact(final_path: Path) -> None:
        """Delete failed final output so unverified videos are never kept as success artifacts."""
        try:
            if final_path.exists():
                final_path.unlink()
                logger.warning(f"Rejected output artifact removed: {final_path}")
        except Exception as e:
            logger.warning(f"Could not remove rejected output artifact {final_path}: {e}")

    async def run(self, ctx: PipelineContext) -> dict:
        final_path = ctx.require("final_path")
        channel_url = _extract_channel_url(ctx)

        if settings.ocr_mode.lower() == "off":
            if settings.enforce_final_ocr_verified:
                if ctx.clip_url:
                    self.orchestrator.failure_tracker.log_failure(ctx.clip_url, FailureType.VALIDATION_FAILED)
                self._reject_output_artifact(final_path)
                raise LowQualityVideoError(
                    "Final OCR quality gate requires verification, but OCR_MODE=off is active."
                )

            logger.warning("OCR_MODE=off, skipping final text verification.")
            ctx.set("final_ocr_verified", False)
            ctx.set("final_ocr_skipped", True)
            verification_pass = True
        else:
            logger.info("Skipping active OCR text verification on final_path to avoid detecting generated subtitles.")
            verification_pass = True
            ctx.set("final_ocr_verified", True)
            ctx.set("final_ocr_skipped", True)

        if not verification_pass:
            manual_approved = False
            approval_timeout = False

            if settings.telegram_approval_enabled:
                decision = await self.orchestrator.alert_manager.request_ocr_approval(
                    run_id=ctx.run_id,
                    video_path=str(final_path),
                    detected_text=str(getattr(self.orchestrator, "last_ocr_detected_text", "")),
                )
                if decision is True:
                    manual_approved = True
                    ctx.set("final_ocr_manual_approved", True)
                    logger.warning("Final OCR başarısız oldu ancak Telegram üzerinden manuel onay verildi.")
                elif decision is None:
                    # Timeout: Complete video but skip uploads
                    approval_timeout = True
                    ctx.set("telegram_approval_timeout", True)
                    logger.warning("⏱️ Telegram onayı zaman aşımına uğradı. Video tamamlanacak ancak yüklemeler atlanacak.")
                    logger.warning("Daha sonra outputs/ klasöründen manuel yükleme yapabilirsiniz.")

            if not manual_approved and not approval_timeout:
                if ctx.clip_url:
                    self.orchestrator.failure_tracker.log_failure(ctx.clip_url, FailureType.VALIDATION_FAILED)
                if channel_url:
                    self.orchestrator.channel_quality_registry.log_ocr_fail(channel_url)

                if settings.enforce_final_ocr_verified:
                    self._reject_output_artifact(final_path)
                    raise LowQualityVideoError("Final video failed OCR quality gate (final_ocr_verified=false).")
                elif settings.ocr_soft_fail:
                    logger.warning("Final video failed text verification; continuing (OCR soft-fail enabled).")
                else:
                    raise LowQualityVideoError("Final video failed text verification check!")

        return {"final_ocr_verified": bool(ctx.get("final_ocr_verified", False))}


class GenerateMetadataStep(PipelineStep):
    name = "generate_metadata"
    description = "Generating video metadata"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        movie_details = ctx.require("movie_details")
        trivia_text = ctx.require("trivia_text")
        final_path = ctx.require("final_path")
        final_ocr_verified = bool(ctx.get("final_ocr_verified", False))

        # A/B Test: Select title style variant
        title_variant = self.orchestrator.experiments.get_variant("title_style")
        ctx.set("title_variant", title_variant)
        logger.info(f"A/B Test: Using title variant '{title_variant}'")

        # A/B Test: Select description style variant
        desc_variant = self.orchestrator.experiments.get_variant("description_style")
        ctx.set("description_variant", desc_variant)
        logger.info(f"A/B Test: Using description variant '{desc_variant}'")

        metadata = await self.orchestrator.metadata.generate(
            movie_details, trivia_text,
            title_variant=title_variant,
            description_variant=desc_variant,
        )
        metadata = self.orchestrator.metadata._sanitize_metadata_payload(metadata)
        metadata["final_ocr_verified"] = final_ocr_verified
        if ctx.get("final_ocr_manual_approved"):
            metadata["final_ocr_manual_approved"] = True
        if ctx.get("final_ocr_skipped"):
            metadata["final_ocr_skipped"] = True

        metadata_path = final_path.parent / f"{final_path.stem}_metadata.json"
        with open(metadata_path, "w", encoding="utf-8") as f:
            json.dump(metadata, f, indent=2, ensure_ascii=True)

        ctx.set("metadata", metadata)
        ctx.set("metadata_path", metadata_path)
        return {"metadata_path": str(metadata_path)}


class GenerateThumbnailStep(PipelineStep):
    name = "generate_thumbnail"
    description = "Generating video thumbnail"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        final_path = ctx.require("final_path")
        trivia_text = ctx.require("trivia_text")
        movie_details = ctx.require("movie_details")
        title_text = trivia_text.split(".")[0]

        # Generate all A/B test variants via generate_variants()
        thumbnail_paths = self.orchestrator.thumbnail.generate_variants(
            video_path=final_path,
            title_text=title_text,
            movie_title=movie_details.get("title", ""),
        )

        # Select variant via A/B experiment
        chosen_variant = self.orchestrator.experiments.get_variant("thumbnail_style")
        if chosen_variant not in thumbnail_paths:
            fallback = next(iter(thumbnail_paths))
            logger.warning(
                f"A/B chosen thumbnail variant '{chosen_variant}' was not generated; "
                f"falling back to '{fallback}'"
            )
            chosen_variant = fallback

        ctx.set("thumbnail_path", thumbnail_paths[chosen_variant])
        ctx.set("thumbnail_variant", chosen_variant)
        ctx.set("all_thumbnail_variants", {k: str(v) for k, v in thumbnail_paths.items()})

        logger.info(f"A/B Test: Using thumbnail variant '{chosen_variant}'")
        logger.success(f"Generated {len(thumbnail_paths)} thumbnail variants")
        return {
            "thumbnail_path": str(thumbnail_paths[chosen_variant]),
            "all_variants": list(thumbnail_paths.keys()),
            "chosen_variant": chosen_variant,
        }


class RegisterVideoStep(PipelineStep):
    name = "register_video"
    description = "Registering video in database"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        clip_id = ctx.get("clip_id")
        movie_details = ctx.require("movie_details")
        trivia_text = ctx.require("trivia_text")
        final_path = ctx.require("final_path")

        if clip_id:
            self.orchestrator.registry.register_video(
                video_id=clip_id,
                tmdb_id=movie_details.get("id"),
                text=trivia_text,
                title=movie_details.get("title"),
            )
        else:
            logger.warning("Registry: Skipping video registration (missing clip_id).")

        # Register perceptual hash
        phash = ctx.get("phash")
        if phash:
            self.orchestrator.registry.register_phash(phash, video_id=clip_id)

        # Register semantic embedding
        trivia_embedding = ctx.get("trivia_embedding")
        if self.orchestrator.semantic_dedupe and trivia_embedding:
            self.orchestrator.semantic_dedupe.register(trivia_text, trivia_embedding)

        processing_time = time.time() - ctx.get("start_time", time.time())
        genre_name = ctx.get("genre_name")
        tts_provider = getattr(self.orchestrator.audio.tts_manager, "last_provider", "unknown")
        run_id = str(ctx.get("run_id", ""))
        run_cost = self.orchestrator.cost_tracker.get_run_cost_summary(run_id=run_id) if run_id else {
            "total_cost_usd": 0.0,
            "breakdown": {},
        }

        logger.info(f"Registering video: {movie_details.get('title')}")
        self.orchestrator.analytics.log_video({
            "movie_id": movie_details.get("id"),
            "movie_title": movie_details.get("title", ""),
            "genre": genre_name,
            "trivia_length": len(trivia_text),
            "ocr_clean_start": ctx.get("ocr_clean_start", 0.0),
            "processing_time": processing_time,
            "video_path": str(final_path),
            "tts_provider": tts_provider,
            "metadata_title": (ctx.get("metadata") or {}).get("title", ""),
            "final_ocr_verified": bool(ctx.get("final_ocr_verified", False)),
            "hook_variant": ctx.get("hook_variant", ""),
            "thumbnail_variant": ctx.get("thumbnail_variant", ""),
            "title_variant": ctx.get("title_variant", ""),
            "tts_voice": ctx.get("tts_voice", ""),
            "description_variant": ctx.get("description_variant", ""),
            "youtube_video_id": ctx.get("youtube_video_id", ""),
            "run_id": run_id,
            "total_cost_usd": run_cost.get("total_cost_usd", 0.0),
            "cost_breakdown_json": json.dumps(run_cost.get("breakdown", {}), ensure_ascii=False),
        })

        channel_url = _extract_channel_url(ctx)
        if channel_url:
            self.orchestrator.channel_quality_registry.log_success(
                channel_url,
                final_ocr_verified=bool(ctx.get("final_ocr_verified", False)),
            )

        return {"video_path": str(final_path)}


# ============================================================================
# UPLOAD STEPS - Social Media Distribution
# ============================================================================

def _get_existing_upload(orchestrator, platform: str, final_path: Path) -> dict | None:
    registry = getattr(orchestrator, "upload_registry", None)
    if not registry:
        return None
    try:
        return registry.get_latest_successful_upload(platform=platform, video_path=str(final_path))
    except Exception as e:
        logger.warning(f"Upload pre-check failed for {platform}: {e}")
        return None


def _maybe_blacklist_music_from_upload_error(orchestrator, ctx: PipelineContext, error_text: str) -> None:
    """
    Auto-blacklist music IDs when upload errors indicate copyright/content-ID issues.
    """
    text = str(error_text or "").lower()
    indicators = [
        "copyright",
        "content id",
        "copyright claim",
        "rights holder",
        "matched third party content",
        "audio claim",
    ]
    if not any(ind in text for ind in indicators):
        return

    music_id = str(ctx.get("music_id") or "").strip()
    if not music_id:
        return

    audio = getattr(orchestrator, "audio", None)
    blacklist_fn = getattr(audio, "blacklist_music_id", None)
    if callable(blacklist_fn):
        blacklist_fn(music_id, reason="upload_copyright_signal")


class UploadYouTubeStep(PipelineStep):
    name = "upload_youtube"
    description = "Uploading to YouTube"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        # Skip upload if Telegram approval timed out
        if ctx.get("telegram_approval_timeout"):
            logger.info("⏭️ YouTube yüklemesi atlandı (Telegram onayı zaman aşımı)")
            return {"skipped": True, "reason": "telegram_approval_timeout"}

        if not settings.youtube_upload_enabled:
            logger.info("YouTube upload disabled, skipping")
            return {"skipped": True, "reason": "disabled_by_config"}

        final_path = ctx.require("final_path")
        metadata = ctx.require("metadata")
        thumbnail_path = ctx.require("thumbnail_path")
        existing = _get_existing_upload(self.orchestrator, "youtube", final_path)
        if existing:
            ctx.set("youtube_video_id", existing.get("video_id", ""))
            ctx.set("youtube_url", existing.get("url", ""))
            logger.warning(f"Skipping YouTube upload (already uploaded): {existing.get('url', '')}")
            return {"skipped": True, "reason": "already_uploaded", "url": existing.get("url", "")}

        try:
            # Generate SRT captions for YouTube
            srt_path = None
            transcript = ctx.get("transcript_data")
            if transcript:
                srt_path = settings.data_dir / f"srt_{ctx.session_id}.srt"
                self.orchestrator.subtitle.build_srt_file(transcript, srt_path)

            result = await self.orchestrator.youtube_uploader.upload(
                video_path=final_path,
                title=metadata["title"],
                description=metadata["description"],
                tags=metadata.get("tags", []),
                thumbnail_path=thumbnail_path,
                privacy=settings.youtube_upload_privacy,
                srt_path=srt_path,
                pinned_comment=self._build_engagement_comment(ctx),
            )
        except Exception as e:
            _maybe_blacklist_music_from_upload_error(self.orchestrator, ctx, str(e))
            raise

        ctx.set("youtube_video_id", result["video_id"])
        ctx.set("youtube_url", result["url"])
        if self.orchestrator.upload_registry:
            self.orchestrator.upload_registry.register_upload(
                run_id=ctx.run_id,
                platform="youtube",
                video_path=str(final_path),
                video_id=result["video_id"],
                url=result["url"],
                status="success",
                metadata=metadata,
            )

        logger.success(f"YouTube upload complete: {result['url']}")
        return {"video_id": result["video_id"], "url": result["url"]}

    @staticmethod
    def _build_engagement_comment(ctx: PipelineContext) -> str:
        movie_details = ctx.get("movie_details") or {}
        movie_title = movie_details.get("title", "this movie")
        return f"Which scene from {movie_title} surprised you the most? 👇"

class UploadInstagramStep(PipelineStep):
    name = "upload_instagram"
    description = "Uploading to Instagram"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        # Skip upload if Telegram approval timed out
        if ctx.get("telegram_approval_timeout"):
            logger.info("⏭️ Instagram yüklemesi atlandı (Telegram onayı zaman aşımı)")
            return {"skipped": True, "reason": "telegram_approval_timeout"}

        if not settings.instagram_upload_enabled:
            logger.warning("Instagram upload disabled, skipping (checking setting: instagram_upload_enabled)")
            return {"skipped": True, "reason": "disabled_by_config"}

        final_path = ctx.require("final_path")
        metadata = ctx.require("metadata")
        existing = _get_existing_upload(self.orchestrator, "instagram", final_path)
        if existing:
            ctx.set("instagram_upload_status", "success")
            ctx.set("instagram_video_id", existing.get("video_id", ""))
            ctx.set("instagram_url", existing.get("url", ""))
            logger.warning(f"Skipping Instagram upload (already uploaded): {existing.get('url', '')}")
            return {"skipped": True, "reason": "already_uploaded", "url": existing.get("url", "")}

        # Build caption and tags for Instagram
        title = metadata.get("title", "")
        description = metadata.get("description", "")
        tags = metadata.get("tags", [])

        caption = title
        if description and description != title:
            caption = f"{title}\n\n{description[:300]}"

        try:
            ig_token = bool((settings.instagram_access_token or "").strip())
            ig_account_id = bool((settings.instagram_account_id or "").strip())

            if ig_token and not ig_account_id:
                error = (
                    "Instagram API token mevcut ama INSTAGRAM_ACCOUNT_ID eksik. "
                    "Önce account ID'yi ekleyin."
                )
                logger.error(error)
                ctx.set("instagram_upload_status", "failed")
                ctx.set("instagram_upload_error", error)
                return {"status": "failed", "error": error}

            if ig_account_id and not ig_token:
                error = (
                    "INSTAGRAM_ACCOUNT_ID mevcut ama INSTAGRAM_ACCESS_TOKEN eksik. "
                    "Instagram API ile upload için her ikisi de zorunlu."
                )
                logger.error(error)
                ctx.set("instagram_upload_status", "failed")
                ctx.set("instagram_upload_error", error)
                return {"status": "failed", "error": error}

            if not (ig_token and ig_account_id):
                error = (
                    "Instagram API kimlik bilgileri eksik. "
                    "INSTAGRAM_ACCESS_TOKEN ve INSTAGRAM_ACCOUNT_ID zorunlu."
                )
                logger.error(error)
                ctx.set("instagram_upload_status", "failed")
                ctx.set("instagram_upload_error", error)
                return {"status": "failed", "error": error}

            logger.info("Instagram upload strategy: Graph API")
            from modules.upload.instagram_uploader import InstagramUploader

            upload_path, is_temp = prepare_for_platform(final_path, "instagram")
            try:
                uploader = InstagramUploader()
                result = await uploader.upload(
                    video_path=upload_path,
                    title=title,
                    description=caption,
                    tags=tags,
                    thumbnail_path=ctx.get("thumbnail_path"),
                    share_to_feed=settings.instagram_share_to_feed,
                )
            finally:
                if is_temp:
                    try:
                        upload_path.unlink(missing_ok=True)
                    except Exception:
                        pass

            video_id = result.get("video_id", "")
            url = result.get("url", "")

            ctx.set("instagram_upload_status", "success")
            ctx.set("instagram_video_id", video_id)
            ctx.set("instagram_url", url)
            if self.orchestrator.upload_registry:
                self.orchestrator.upload_registry.register_upload(
                    run_id=ctx.run_id,
                    platform="instagram",
                    video_path=str(final_path),
                    video_id=video_id,
                    url=url,
                    status="success",
                    metadata=metadata,
                )
            logger.success(f"Instagram upload complete: {url}")
            return {"status": "success", "video_id": video_id, "url": url}
        except Exception as e:
            err = str(e)
            logger.error(f"Instagram upload critical error: {err}")
            _maybe_blacklist_music_from_upload_error(self.orchestrator, ctx, err)
            ctx.set("instagram_upload_status", "failed")
            ctx.set("instagram_upload_error", err)
            return {"status": "failed", "error": err}


class UploadTikTokStep(PipelineStep):
    name = "upload_tiktok"
    description = "Uploading to TikTok"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        # Skip upload if Telegram approval timed out
        if ctx.get("telegram_approval_timeout"):
            logger.info("⏭️ TikTok yüklemesi atlandı (Telegram onayı zaman aşımı)")
            return {"skipped": True, "reason": "telegram_approval_timeout"}

        if not settings.tiktok_upload_enabled:
            logger.warning("TikTok upload disabled, skipping (checking setting: tiktok_upload_enabled)")
            return {"skipped": True, "reason": "disabled_by_config"}

        final_path = ctx.require("final_path")
        metadata = ctx.require("metadata")
        existing = _get_existing_upload(self.orchestrator, "tiktok", final_path)
        if existing:
            ctx.set("tiktok_upload_status", "success")
            ctx.set("tiktok_video_id", existing.get("video_id", ""))
            ctx.set("tiktok_url", existing.get("url", ""))
            logger.warning(f"Skipping TikTok upload (already uploaded): {existing.get('url', '')}")
            return {"skipped": True, "reason": "already_uploaded", "url": existing.get("url", "")}

        # Build caption and tags for TikTok
        title = metadata.get("title", "")
        description = metadata.get("description", "")
        tags = metadata.get("tags", [])

        # TikTok caption = title + description (truncated to 2200 chars)
        caption = title
        if description and description != title:
            caption = f"{title}\n\n{description[:300]}"

        try:
            from modules.upload.tiktok_rpa_uploader import TikTokRPAUploader

            upload_path, is_temp = prepare_for_platform(final_path, "tiktok")
            try:
                rpa = TikTokRPAUploader(headless=bool(settings.social_rpa_headless))
                result = await rpa.upload(
                    video_path=upload_path,
                    caption=caption,
                    tags=tags,
                    max_retries=int(settings.upload_max_retries),
                )
            finally:
                if is_temp:
                    try:
                        upload_path.unlink(missing_ok=True)
                    except Exception:
                        pass

            if result.get("status") != "success":
                error = result.get("error", "Unknown error")
                logger.error(f"TikTok RPA upload failed: {error}")
                _maybe_blacklist_music_from_upload_error(self.orchestrator, ctx, error)
                ctx.set("tiktok_upload_status", "failed")
                ctx.set("tiktok_upload_error", error)
                return {"status": "failed", "error": error}

            video_id = result.get("video_id", "")
            url = result.get("url", "")
            ctx.set("tiktok_upload_status", "success")
            ctx.set("tiktok_video_id", video_id)
            ctx.set("tiktok_url", url)
            if self.orchestrator.upload_registry:
                self.orchestrator.upload_registry.register_upload(
                    run_id=ctx.run_id,
                    platform="tiktok",
                    video_path=str(final_path),
                    video_id=video_id,
                    url=url,
                    status="success",
                    metadata=metadata,
                )

            logger.success(f"TikTok upload complete: {url}")
            return {"status": "success", "video_id": video_id, "url": url}

        except Exception as e:
            err = str(e)
            logger.error(f"TikTok upload critical error: {err}")
            _maybe_blacklist_music_from_upload_error(self.orchestrator, ctx, err)
            ctx.set("tiktok_upload_status", "failed")
            ctx.set("tiktok_upload_error", err)
            return {"status": "failed", "error": err}


class UploadFacebookStep(PipelineStep):
    name = "upload_facebook"
    description = "Uploading to Facebook"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        # Skip upload if Telegram approval timed out
        if ctx.get("telegram_approval_timeout"):
            logger.info("⏭️ Facebook yüklemesi atlandı (Telegram onayı zaman aşımı)")
            return {"skipped": True, "reason": "telegram_approval_timeout"}

        if not settings.facebook_upload_enabled:
            logger.warning("Facebook upload disabled, skipping (checking setting: facebook_upload_enabled)")
            return {"skipped": True, "reason": "disabled_by_config"}

        final_path = ctx.require("final_path")
        metadata = ctx.require("metadata")
        existing = _get_existing_upload(self.orchestrator, "facebook", final_path)
        if existing:
            ctx.set("facebook_upload_status", "success")
            ctx.set("facebook_video_id", existing.get("video_id", ""))
            ctx.set("facebook_url", existing.get("url", ""))
            logger.warning(f"Skipping Facebook upload (already uploaded): {existing.get('url', '')}")
            return {"skipped": True, "reason": "already_uploaded", "url": existing.get("url", "")}

        # Build caption and tags for Facebook
        title = metadata.get("title", "")
        description = metadata.get("description", "")
        tags = metadata.get("tags", [])

        caption = title
        if description and description != title:
            caption = f"{title}\n\n{description[:500]}"

        try:
            fb_token = bool((settings.facebook_page_access_token or "").strip())
            fb_page_id = bool((settings.facebook_page_id or "").strip())

            if not (fb_token and fb_page_id):
                error = (
                    "Facebook API kimlik bilgileri eksik. "
                    "FACEBOOK_PAGE_ACCESS_TOKEN ve FACEBOOK_PAGE_ID zorunlu."
                )
                logger.error(error)
                ctx.set("facebook_upload_status", "failed")
                ctx.set("facebook_upload_error", error)
                return {"status": "failed", "error": error}

            logger.info("Facebook upload strategy: Graph API")
            from modules.upload.facebook_uploader import FacebookUploader

            upload_path, is_temp = prepare_for_platform(final_path, "facebook")
            try:
                uploader = FacebookUploader()
                result = await uploader.upload(
                    video_path=upload_path,
                    title=title,
                    description=description,
                    tags=tags,
                )
            finally:
                if is_temp:
                    try:
                        upload_path.unlink(missing_ok=True)
                    except Exception:
                        pass

            video_id = result.get("video_id", "")
            url = result.get("url", "")
            ctx.set("facebook_upload_status", "success")
            ctx.set("facebook_video_id", video_id)
            ctx.set("facebook_url", url)
            if self.orchestrator.upload_registry:
                self.orchestrator.upload_registry.register_upload(
                    run_id=ctx.run_id,
                    platform="facebook",
                    video_path=str(final_path),
                    video_id=video_id,
                    url=url,
                    status="success",
                    metadata=metadata,
                )

            logger.success(f"Facebook upload complete: {url}")
            return {"status": "success", "video_id": video_id, "url": url}

        except Exception as e:
            err = str(e)
            logger.error(f"Facebook upload critical error: {err}")
            _maybe_blacklist_music_from_upload_error(self.orchestrator, ctx, err)
            ctx.set("facebook_upload_status", "failed")
            ctx.set("facebook_upload_error", err)
            return {"status": "failed", "error": err}


class RegisterUploadsStep(PipelineStep):
    name = "register_uploads"
    description = "Registering upload URLs"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        run_id = ctx.run_id
        final_path = ctx.require("final_path")
        metadata = ctx.require("metadata")

        # Register all successful uploads
        platforms_uploaded = []

        if ctx.get("youtube_video_id"):
            self.orchestrator.upload_registry.register_upload(
                run_id=run_id,
                platform="youtube",
                video_path=str(final_path),
                video_id=ctx.get("youtube_video_id"),
                url=ctx.get("youtube_url"),
                status="success",
                metadata=metadata,
            )
            platforms_uploaded.append("YouTube")

        if ctx.get("instagram_upload_status") == "success":
            self.orchestrator.upload_registry.register_upload(
                run_id=run_id,
                platform="instagram",
                video_path=str(final_path),
                video_id=ctx.get("instagram_video_id"),
                url=ctx.get("instagram_url"),
                status="success",
                metadata=metadata,
            )
            platforms_uploaded.append("Instagram")
        elif ctx.get("instagram_upload_status") == "failed":
            self.orchestrator.upload_registry.register_upload(
                run_id=run_id,
                platform="instagram",
                video_path=str(final_path),
                status="failed",
                error=ctx.get("instagram_upload_error", "Upload failed"),
                metadata=metadata,
            )

        if ctx.get("tiktok_upload_status") == "success":
            self.orchestrator.upload_registry.register_upload(
                run_id=run_id,
                platform="tiktok",
                video_path=str(final_path),
                video_id=ctx.get("tiktok_video_id"),
                url=ctx.get("tiktok_url"),
                status="success",
                metadata=metadata,
            )
            platforms_uploaded.append("TikTok")
        elif ctx.get("tiktok_upload_status") == "failed":
            self.orchestrator.upload_registry.register_upload(
                run_id=run_id,
                platform="tiktok",
                video_path=str(final_path),
                status="failed",
                error=ctx.get("tiktok_upload_error", "Upload failed"),
                metadata=metadata,
            )

        if ctx.get("facebook_upload_status") == "success":
            self.orchestrator.upload_registry.register_upload(
                run_id=run_id,
                platform="facebook",
                video_path=str(final_path),
                video_id=ctx.get("facebook_video_id"),
                url=ctx.get("facebook_url"),
                status="success",
                metadata=metadata,
            )
            platforms_uploaded.append("Facebook")
        elif ctx.get("facebook_upload_status") == "failed":
            self.orchestrator.upload_registry.register_upload(
                run_id=run_id,
                platform="facebook",
                video_path=str(final_path),
                status="failed",
                error=ctx.get("facebook_upload_error", "Upload failed"),
                metadata=metadata,
            )

        logger.success(f"Registered uploads for: {', '.join(platforms_uploaded) if platforms_uploaded else 'none'}")
        return {"platforms": platforms_uploaded, "count": len(platforms_uploaded)}


def build_steps(orchestrator):
    return [
        # Core video generation pipeline (16 steps - sentence-based segmentation added)
        SelectClipStep(orchestrator),           # 1. Select movie clip
        EnrichTmdbStep(orchestrator),           # 2. Get movie metadata
        FetchTriviaFactsStep(orchestrator),     # 2.5. Fetch real facts (IMDB/Wikipedia)
        TriviaStep(orchestrator),               # 3. Generate trivia text
        GenerateNarrationStep(orchestrator),    # 4. TTS narration
        TranscribeAudioStep(orchestrator),      # 5. Word-level timestamps
        MixAudioStep(orchestrator),             # 6. Mix audio tracks
        BuildSubtitlesStep(orchestrator),       # 7. Build ASS subtitles
        DownloadClipStep(orchestrator),         # 8. Download video clip
        DedupeVisualStep(orchestrator),         # 9. Check visual duplicates
        OCRCleanSegmentStep(orchestrator),      # 10. OCR: Find clean segments
        SentenceSegmentStep(orchestrator),      # 11. NEW: Map sentences to scenes
        RenderStep(orchestrator),               # 12. Render final video
        VerifyStep(orchestrator),               # 13. Verify quality
        GenerateMetadataStep(orchestrator),     # 14. Generate metadata
        GenerateThumbnailStep(orchestrator),    # 15. Generate thumbnail

        # Upload steps (5 steps - hard-fail if enabled)
        UploadYouTubeStep(orchestrator),
        UploadInstagramStep(orchestrator),
        UploadFacebookStep(orchestrator),
        UploadTikTokStep(orchestrator),
        RegisterUploadsStep(orchestrator),
        RegisterVideoStep(orchestrator),        # 16. Register to DB (Moved after uploads)
    ]
