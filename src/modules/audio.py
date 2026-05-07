"""
Audio processing pipeline
"""

from pathlib import Path
from typing import Dict, List
from datetime import datetime
import random
import subprocess

import httpx
import json
import aiofiles
from loguru import logger


from config.settings import settings

from utils.retry import async_retry_on_api_error
from utils.ffmpeg_wrapper import mix_audio
from utils.rate_limiter import wait_for_rate_limit
from modules.tts_provider import TTSManager


class AudioPipeline:
    """Audio processing pipeline"""
    
    def __init__(self):
        self.data_dir = settings.data_dir
        self.data_dir.mkdir(exist_ok=True)
        
        # TTS Manager (OpenAI primary, ElevenLabs fallback)
        self.tts_manager = TTSManager()
        
        # Load music blacklist
        self.blacklist_path = Path("config/music_blacklist.json")
        self.music_blacklist = self._load_blacklist()
        self.recent_music_path = self.data_dir / "music_recent_ids.json"
        self.recent_music_ids = self._load_recent_music_ids()

    def _load_blacklist(self) -> List[str]:
        """Load music video IDs from blacklist file"""
        if not self.blacklist_path.exists():
            return []
        try:
            with open(self.blacklist_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return [str(x).strip() for x in data if str(x).strip()]
            return []
        except Exception as e:
            logger.warning(f"Failed to load music blacklist: {e}")
            return []

    def _save_blacklist(self) -> None:
        """Persist music blacklist to disk (atomic write via temp file)."""
        try:
            self.blacklist_path.parent.mkdir(parents=True, exist_ok=True)
            deduped = []
            for item in self.music_blacklist:
                sid = str(item).strip()
                if sid and sid not in deduped:
                    deduped.append(sid)
            tmp_path = self.blacklist_path.with_suffix(".tmp")
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(deduped, f, ensure_ascii=False, indent=2)
            tmp_path.replace(self.blacklist_path)
            self.music_blacklist = deduped
        except Exception as e:
            logger.warning(f"Failed to save music blacklist: {e}")

    def blacklist_music_id(self, video_id: str, reason: str = "") -> bool:
        """
        Add a music video ID to blacklist automatically.
        Returns True when a new ID is added.
        """
        vid = str(video_id or "").strip()
        if not vid:
            return False
        if vid in self.music_blacklist:
            return False
        self.music_blacklist.append(vid)
        self._save_blacklist()
        if reason:
            logger.warning(f"Music ID blacklisted: {vid} (reason: {reason})")
        else:
            logger.warning(f"Music ID blacklisted: {vid}")
        return True

    def _load_recent_music_ids(self) -> List[str]:
        if not self.recent_music_path.exists():
            return []
        try:
            with open(self.recent_music_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return [str(x) for x in data if str(x).strip()]
        except Exception as e:
            logger.warning(f"Failed to load recent music history: {e}")
        return []

    def _save_recent_music_ids(self) -> None:
        """Persist recent music IDs to disk (atomic write via temp file)."""
        try:
            self.recent_music_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.recent_music_path.with_suffix(".tmp")
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(self.recent_music_ids, f, ensure_ascii=False, indent=2)
            tmp_path.replace(self.recent_music_path)
        except Exception as e:
            logger.warning(f"Failed to save recent music history: {e}")

    def _register_music_pick(self, video_id: str) -> None:
        video_id = str(video_id or "").strip()
        if not video_id:
            return
        # Move to tail (most recent) and trim
        self.recent_music_ids = [x for x in self.recent_music_ids if x != video_id]
        self.recent_music_ids.append(video_id)
        keep_n = max(1, int(settings.audio_recent_history_size))
        self.recent_music_ids = self.recent_music_ids[-keep_n:]
        self._save_recent_music_ids()

    def _pick_diverse_music_id(self, candidate_ids: List[str]) -> str:
        """
        Pick a music ID with strict anti-repetition and forced randomness.
        """
        uniq = []
        for cid in candidate_ids:
            if cid and cid not in uniq:
                uniq.append(cid)
        if not uniq:
            raise ValueError("No candidate music IDs")

        # Load history
        recent = set(self.recent_music_ids) # Use full history
        fresh = [cid for cid in uniq if cid not in recent]

        logger.info(f"Music Selection: {len(uniq)} candidates, {len(fresh)} fresh, {len(recent)} in history")

        # Logic:
        # 1. 30% chance to pick COMPLETELY RANDOM from candidates (even if used before, for chaos/variety)
        #    BUT only if we have enough candidates
        if len(uniq) > 5 and random.random() < 0.30:
             logger.info("🎲 Dice roll: Picking completely random track from candidates for variety")
             chosen = random.choice(uniq)
             self._register_music_pick(chosen)
             return chosen

        # 2. If we have fresh tracks, pick one of them
        if fresh:
            chosen = random.choice(fresh)
            logger.info(f"✨ Picking FRESH track: {chosen}")
            self._register_music_pick(chosen)
            return chosen

        # 3. If all candidates are used, pick the LEAST RECENTLY USED one
        # (This effectively rotates the pool)
        # Find which candidate appears earliest in history (or not at all)
        # Since 'fresh' is empty, all are in history.
        # recent_music_ids is ordered [oldest, ..., newest]
        
        # We want the candidate that has the SMALLEST index in recent_music_ids (which means it was used longest ago)
        # But wait, recent_music_ids might not contain all candidates if history size is small.
        # Actually logic is: pick from uniq.
        
        # Simple fallback: Pick random from uniq
        logger.warning("♻️ All candidates seen recently. Picking random from available pool.")
        chosen = random.choice(uniq)
        self._register_music_pick(chosen)
        return chosen

    async def text_to_speech(self, text: str, output_path: Path = None, voice: str = None) -> Path:
        """
        Convert text to speech using TTS manager
        
        Args:
            text: Text to convert
            output_path: Optional custom output path
            voice: TTS voice variant for A/B testing (e.g. 'guy', 'ryan')
            
        Returns:
            Path to audio file
        """
        if output_path is None:
            output_path = self.data_dir / "narration.mp3"
        
        # Use TTS manager with automatic fallback
        raw_audio = await self.tts_manager.text_to_speech(text, output_path, voice=voice)
        
        # Post-process TTS audio to remove awkward silences (Jump Cut effect for max retention)
        try:
            logger.info("Applying silence removal (jump-cut effect) to narration...")
            silence_path = raw_audio.parent / (raw_audio.stem + "_silenced" + raw_audio.suffix)
            
            silence_cmd = [
                "ffmpeg", "-y", "-i", str(raw_audio),
                "-filter:a", (
                    "silenceremove=stop_periods=-1:stop_duration=0.3:stop_threshold=-40dB," # Slightly less aggressive
                    "apad=pad_dur=0.2" # ADD small safety pad at the very end ONLY (after silence removal)
                ),
                str(silence_path)
            ]
            
            subprocess.run(
                silence_cmd,
                capture_output=True,
                check=True,
                timeout=30,
            )
            
            if silence_path.exists() and silence_path.stat().st_size > 0:
                if raw_audio.exists() and raw_audio.resolve() != silence_path.resolve():
                    raw_audio.unlink()
                raw_audio = silence_path
                logger.success("Silence removal applied successfully.")
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError, FileNotFoundError, Exception) as e:
            logger.warning(f"Silence removal failed; using original audio. Error: {e}")
            if silence_path.exists():
                try: silence_path.unlink()
                except Exception: pass

        # Apply 3-phase dynamic speed curve (slow intro → fast middle → slow outro)
        raw_audio = self._apply_dynamic_speed(raw_audio)

        # Apply speed adjustment if needed (only for providers that don't handle it natively)
        if settings.tts_speed != 1.0 and getattr(self.tts_manager, "last_provider", "").lower() == "openai":
            logger.info(f"Adjusting OpenAI TTS speed to {settings.tts_speed}x...")
            # Use same directory as output_path but different name
            speed_path = output_path.parent / (output_path.stem + "_speed" + output_path.suffix)
            cmd = [
                "ffmpeg", "-y", "-i", str(raw_audio),
                "-filter:a", f"atempo={settings.tts_speed}",
                str(speed_path)
            ]
            try:
                subprocess.run(
                    cmd,
                    capture_output=True,
                    check=True,
                    timeout=int(settings.audio_speed_adjust_timeout_sec),
                )
            except subprocess.TimeoutExpired:
                logger.warning("OpenAI TTS speed adjustment timed out; using raw audio.")
                try:
                    if speed_path.exists():
                        speed_path.unlink()
                except Exception:
                    pass
                return raw_audio
            except (subprocess.CalledProcessError, FileNotFoundError) as e:
                logger.warning(f"OpenAI TTS speed adjustment failed; using raw audio. Error: {e}")
                try:
                    if speed_path.exists():
                        speed_path.unlink()
                except Exception:
                    pass
                return raw_audio

            if not speed_path.exists() or speed_path.stat().st_size == 0:
                logger.warning("Speed-adjusted audio missing/empty; using raw audio.")
                return raw_audio

            # Speed-adjusted file is valid; cleanup intermediate raw audio.
            try:
                if raw_audio.exists() and raw_audio.resolve() != speed_path.resolve():
                    raw_audio.unlink()
            except Exception:
                pass
            return speed_path
            
        return raw_audio
    
    @async_retry_on_api_error(max_attempts=settings.api_retry_attempts)
    async def transcribe(self, audio_path: Path) -> Dict:
        """
        Transcribe audio using Deepgram
        
        Args:
            audio_path: Path to audio file
            
        Returns:
            Transcript data with word-level timing
        """
        url = settings.deepgram_api_url
        headers = {
            "Authorization": f"Token {settings.deepgram_api_key}",
        }
        
        logger.info("Transcribing audio...")
        await wait_for_rate_limit("deepgram")
        
        async def _iter_audio_chunks(path: Path, chunk_size: int = 1024 * 1024):
            async with aiofiles.open(path, "rb") as f:
                while True:
                    chunk = await f.read(chunk_size)
                    if not chunk:
                        break
                    yield chunk

        async with httpx.AsyncClient(timeout=float(settings.audio_transcribe_http_timeout_sec)) as client:
            response = await client.post(
                url,
                headers=headers,
                content=_iter_audio_chunks(audio_path),
            )
            response.raise_for_status()
            data = response.json()
        
        logger.success("Transcription completed")
        return data
    
    def map_genre_to_music(self, genres: List[str]) -> str:
        """
        Map movie genres to music keyword
        
        Args:
            genres: List of genre names
            
        Returns:
            Music search keyword
        """
        genres_lower = [g.lower() for g in genres]
        
        for genre in genres_lower:
            if genre in settings.genre_music_map:
                keyword = settings.genre_music_map[genre]
                logger.info(f"Mapped genre '{genre}' to music: {keyword}")
                return f"{keyword} background music"
        
        logger.info(f"No genre match, using default: {settings.default_music_keyword}")
        return settings.default_music_keyword

    async def find_music(self, music_query: str, genre_name: str = "drama") -> str:
        """
        Find music using DYNAMIC-FIRST search strategy.
        Prioritizes a fresh YouTube search, then falls back to verified whitelist.
        """
        logger.info(f"Finding music for genre '{genre_name}' (Search-First Strategy)")

        # 1. DYNAMIC SEARCH TIER (Primary)
        moods = ["cinematic", "epic", "dramatic", "intense", "emotional", "dark", "suspenseful", "powerful"]
        styles = ["soundtrack", "background music", "score", "theme", "instrumental"]
        extras = ["no copyright", "royalty free"]
        
        dynamic_queries = []
        # Query 1: Original query + "no copyright"
        dynamic_queries.append(f"{music_query} no copyright")
        # Query 2: Genre + Mood + Style
        dynamic_queries.append(f"{genre_name} {random.choice(moods)} {random.choice(styles)} {random.choice(extras)}")
        # Query 3: Broad search
        dynamic_queries.append(f"best {genre_name} music {datetime.now().year} no copyright")

        url = settings.youtube_search_url
        for tier_index, query in enumerate(dynamic_queries, 1):
            logger.info(f"Music Search Tier {tier_index}/{len(dynamic_queries)}: {query}")
            params = {
                "key": settings.youtube_api_key,
                "part": "snippet",
                "q": query,
                "type": "video",
                "videoLicense": "creativeCommon",
                "videoCategoryId": "10",
                "maxResults": 10,
                "order": "viewCount",
                "videoDuration": "medium",
            }

            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    response = await client.get(url, params=params)
                    response.raise_for_status()
                    data = response.json()

                items = data.get("items", [])
                valid_ids = [
                    item["id"]["videoId"] for item in items 
                    if item["id"]["videoId"] not in self.music_blacklist
                ]

                if valid_ids:
                    # Pick from top candidates to ensure quality but maintain variety
                    chosen_id = self._pick_diverse_music_id(valid_ids[:5])
                    logger.success(f"✓ Dynamic music found: {chosen_id}")
                    return chosen_id
            except Exception as e:
                logger.warning(f"Tier {tier_index} search failed: {e}")

        # 2. WHITELIST FALLBACK TIER (Secondary)
        logger.info(f"Dynamic search failed for '{genre_name}'. Falling back to verified whitelist...")
        
        whitelist_path = Path("config/music_whitelist.json")
        if whitelist_path.exists():
            try:
                with open(whitelist_path, "r", encoding="utf-8") as f:
                    whitelist_data = json.load(f)
                
                genre_lower = genre_name.lower()
                whitelist_tracks = whitelist_data.get("genre_tracks", {}).get(genre_lower, [])
                valid_tracks = [t for t in whitelist_tracks if t not in self.music_blacklist]
                
                if valid_tracks:
                    chosen_id = self._pick_diverse_music_id(valid_tracks)
                    logger.success(f"🛡️ Using Whitelisted Track for '{genre_name}': {chosen_id}")
                    return chosen_id
            except Exception as e:
                logger.error(f"Failed to process music whitelist: {e}")

        # 3. GENERIC FALLBACK (Last Resort)
        logger.warning(f"No specific music found for '{genre_name}'. Using generic fallback.")
        return self._get_fallback_music(genre_name)


    def _get_fallback_music(self, query: str) -> str:
        """Get appropriate fallback music based on genre or query from whitelist"""
        query = query.lower()
        
        whitelist_path = Path("config/music_whitelist.json")
        if not whitelist_path.exists():
            # Emergency hardcoded fallback if config missing
            return "mXmS_1U7D7A"
            
        try:
            with open(whitelist_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            fallbacks = data.get("genre_tracks", {})
            generic_pool = data.get("generic_pool", ["mXmS_1U7D7A"])
        except Exception as e:
            logger.error(f"Failed to load music whitelist for fallbacks: {e}")
            return "mXmS_1U7D7A"
        
        # Search for matching genre in the query
        for key, ids in fallbacks.items():
            if key in query:
                available_ids = [v for v in ids if v not in self.music_blacklist]
                if not available_ids:
                    continue
                video_id = self._pick_diverse_music_id(available_ids)
                logger.info(f"Using randomized fallback for '{key}': {video_id}")
                return video_id
                
        # Generic Default Pool
        available_generic = [v for v in generic_pool if v not in self.music_blacklist]
        if not available_generic:
            return generic_pool[0]

        video_id = self._pick_diverse_music_id(available_generic)
        logger.info(f"No specific fallback for '{query}', using random generic track: {video_id}")
        return video_id

    
    async def _download_specific_id(self, video_id: str, output_path: Path) -> Path:
        """Internal helper for direct ID download without logic layers"""
        url = f"https://youtu.be/{video_id}"
        cmd = [
            "yt-dlp",
            "--js-runtimes", "node",
            "--extractor-args", "youtube:player-client=android,web;n_sig_helper=1",
            "-x", "--audio-format", "mp3", "--audio-quality", "1",
            "--no-playlist", "--geo-bypass",
            "--user-agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "-o", str(output_path),
            url
        ]
        # Use sync subprocess for simplicity as per existing pattern
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=int(settings.audio_ffmpeg_timeout_sec))
        if result.returncode != 0:
            raise RuntimeError(f"Direct ID download failed: {result.stderr}")
        return output_path

    async def download_music(self, video_id: str, genre_name: str = "drama", output_path: Path = None) -> Path:
        """
        Download music from YouTube with multi-tiered fallbacks (Local -> YouTube -> Whitelist -> Silent)
        """
        if output_path is None:
            output_path = self.data_dir / "music.mp3"

        # TIER 1: Check Local Assets
        if settings.use_local_music or settings.force_local_music:
            local_music_dir = Path("assets/music")
            local_files = list(local_music_dir.glob(f"{genre_name}.mp3"))
            if not local_files:
                local_files = list(local_music_dir.glob("generic.mp3")) or list(local_music_dir.glob("*.mp3"))
            
            if local_files:
                local_file = random.choice(local_files)
                logger.success(f"Using local music asset: {local_file.name}")
                import shutil
                shutil.copy(local_file, output_path)
                return output_path
            elif settings.force_local_music:
                logger.warning("force_local_music enabled but no local assets found; using silent fallback.")
                return self._create_silent_audio(output_path)

        # TIER 2: Primary YouTube Download (The ID passed from find_music)
        logger.info(f"Downloading music: https://youtu.be/{video_id}")
        try:
            return await self._download_specific_id(video_id, output_path)
        except Exception as e:
            logger.warning(f"Initial music download failed ({video_id}): {e}")
            
            # TIER 3: Whitelist Retry (Safety Net)
            logger.info(f"Attempting fallback to verified whitelist for genre '{genre_name}'...")
            try:
                whitelist_path = Path("config/music_whitelist.json")
                if whitelist_path.exists():
                    with open(whitelist_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    
                    genre_ids = data.get("genre_tracks", {}).get(genre_name.lower(), [])
                    valid_fallback_ids = [v for v in genre_ids if v != video_id and v not in self.music_blacklist]
                    
                    if valid_fallback_ids:
                        fallback_id = random.choice(valid_fallback_ids)
                        logger.info(f"Retrying with whitelist fallback: {fallback_id}")
                        return await self._download_specific_id(fallback_id, output_path)
            except Exception as ew:
                logger.warning(f"Whitelist retry failed: {ew}")

            # TIER 4: Safe Pool Fallback
            for f_id in list(settings.audio_safe_fallback_pool):
                if f_id != video_id and f_id not in self.music_blacklist:
                    logger.info(f"Retrying with hardcoded safe fallback: {f_id}")
                    try:
                        return await self._download_specific_id(f_id, output_path)
                    except Exception:
                        continue

            # TIER 5: Silent Fallback (Last Resort)
            return self._create_silent_audio(output_path)


    def _apply_dynamic_speed(self, audio_path: Path) -> Path:
        """
        Apply a 3-phase speed curve to TTS audio for improved retention:
          - Intro (~3s): slower delivery for dramatic hook impact
          - Middle: faster delivery to pack in information
          - Outro (~2.5s): slower for tension on the loop-ending cliffhanger

        Uses FFmpeg atrim+atempo+concat per segment.
        Returns the processed path (or original if disabled/failed).
        """
        if not getattr(settings, "audio_tts_dynamic_speed_enabled", True):
            return audio_path

        try:
            probe = subprocess.run(
                [
                    "ffprobe", "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1",
                    str(audio_path),
                ],
                capture_output=True, text=True, timeout=15,
            )
            duration = float(probe.stdout.strip())
        except Exception as e:
            logger.warning(f"Dynamic speed: ffprobe failed ({e}); skipping.")
            return audio_path

        if duration < 8.0:
            logger.debug("Dynamic speed: audio too short (<8s); skipping.")
            return audio_path

        intro_end = min(3.0, duration * 0.15)
        outro_start = max(duration - 2.5, intro_end + 1.0)

        # Safety: degenerate segments shouldn't happen but guard anyway
        if outro_start <= intro_end + 0.5:
            logger.debug("Dynamic speed: segments too short to split; skipping.")
            return audio_path

        speed_intro = float(getattr(settings, "audio_tts_speed_intro", 1.0))
        speed_middle = float(getattr(settings, "audio_tts_speed_middle", 1.18))
        speed_outro = float(getattr(settings, "audio_tts_speed_outro", 0.95))

        out_path = audio_path.parent / (audio_path.stem + "_dynspd" + audio_path.suffix)

        cmd = [
            "ffmpeg", "-y", "-i", str(audio_path),
            "-filter_complex",
            (
                f"[0:a]atrim=0:{intro_end:.3f},asetpts=PTS-STARTPTS,atempo={speed_intro:.2f}[intro];"
                f"[0:a]atrim={intro_end:.3f}:{outro_start:.3f},asetpts=PTS-STARTPTS,atempo={speed_middle:.2f}[mid];"
                f"[0:a]atrim={outro_start:.3f},asetpts=PTS-STARTPTS,atempo={speed_outro:.2f}[out];"
                f"[intro][mid][out]concat=n=3:v=0:a=1[aout]"
            ),
            "-map", "[aout]",
            str(out_path),
        ]

        try:
            subprocess.run(cmd, capture_output=True, check=True, timeout=60)
            if out_path.exists() and out_path.stat().st_size > 0:
                try:
                    if audio_path.exists():
                        audio_path.unlink()
                except Exception:
                    pass
                logger.success(
                    f"Dynamic speed applied: intro={speed_intro}x, "
                    f"middle={speed_middle}x, outro={speed_outro}x "
                    f"(breakpoints: {intro_end:.1f}s / {outro_start:.1f}s)"
                )
                return out_path
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, Exception) as e:
            logger.warning(f"Dynamic speed application failed: {e}")
            if out_path.exists():
                try:
                    out_path.unlink()
                except Exception:
                    pass

        return audio_path

    async def close(self) -> None:
        """Release long-lived provider clients."""
        try:
            await self.tts_manager.close()
        except Exception:
            pass


    def create_master_audio(
        self,
        narration_path: Path,
        music_path: Path,
        output_path: Path = None
    ) -> Path:
        """
        Mix narration and background music
        """
        if output_path is None:
            output_path = self.data_dir / "master_audio.wav"
        
        logger.info("Mixing audio tracks...")
        
        mix_audio(
            narration_path=narration_path,
            music_path=music_path,
            output_path=output_path,
            narration_volume=settings.narration_volume,
            music_volume=settings.music_volume,
        )
        
        logger.success(f"Audio mixed: {output_path}")
        return output_path

    def _create_silent_audio(self, output_path: Path, duration: float = None) -> Path:
        """
        Create a short silent audio file as a last-resort fallback.
        """
        if duration is None:
            duration = float(settings.audio_default_silent_duration_sec)
        logger.warning("Creating silent audio fallback...")
        cmd = [
            "ffmpeg",
            "-y",
            "-f", "lavfi",
            "-i", f"anullsrc=r={settings.audio_sample_rate}:cl=stereo",
            "-t", str(duration),
            "-q:a", "9",
            str(output_path),
        ]
        # Issue #2: Timeout for silent audio generation
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=int(settings.audio_silent_fallback_timeout_sec),
        )
        if result.returncode != 0:
            raise RuntimeError(f"Silent audio generation failed: {result.stderr}")
        return output_path
