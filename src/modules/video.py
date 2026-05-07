"""
Video processing pipeline
"""

from pathlib import Path
import subprocess
import random
import json
import re
import math
import shutil
import time
from urllib.parse import urlparse, parse_qs

from loguru import logger

from config.settings import settings

from utils.ffmpeg_wrapper import (
    get_video_duration,
    render_final_video,
)

# Phase 1: Infrastructure layer import
from infrastructure.clients import (
    YtdlpClient,
    YtdlpError,
    VideoUnavailableError,
    QualityNotAvailableError,
    NetworkTimeoutError,
    AgeRestrictedError,
    FormatNotAvailableError,
)
from utils.exceptions import ContentQualityError, TransientError
from domain.entities import Channel
from domain.services import ClipSelector, TitleParser
from infrastructure.repositories import YouTubeClipRepository
from application.use_cases import SelectRandomClipUseCase
from application.dto import SelectClipRequest
from database.channel_quality_registry import ChannelQualityRegistry
from modules.tmdb import TMDBClient


class VideoPipeline:
    """Video processing pipeline"""

    def __init__(self):
        self.data_dir = settings.data_dir
        self.output_dir = settings.output_dir
        self.data_dir.mkdir(exist_ok=True)
        self.output_dir.mkdir(exist_ok=True)
        self.clip_channels = settings.movie_clip_channels_search_keywords
        self.clip_channel_urls = settings.movie_clip_channel_urls
        self.clip_channel_aliases = dict(settings.movie_clip_channel_aliases or {})

        # Phase 1: Initialize yt-dlp client (async wrapper)
        self.ytdlp = YtdlpClient(timeout=int(settings.ytdlp_timeout_sec))
        self.ytdlp.cache_ttl_sec = max(0, int(settings.clip_channel_cache_ttl_sec))
        self.ytdlp.cache_max_entries = max(8, int(settings.clip_channel_cache_max_entries))
        # Architecture simplification: repository + domain services + use case wiring
        self.clip_repo = YouTubeClipRepository(self.ytdlp)
        self.title_parser = TitleParser()
        self.clip_selector = ClipSelector()
        self.select_clip_use_case = SelectRandomClipUseCase(
            clip_repository=self.clip_repo,
            clip_selector=self.clip_selector,
            title_parser=self.title_parser,
        )
        self.channel_quality_registry = ChannelQualityRegistry()
        self.download_cache_dir = self.data_dir / "download_cache"
        self.download_cache_dir.mkdir(parents=True, exist_ok=True)
        
        # 🆕 TMDB Client for direct trailer fetching
        self.tmdb = TMDBClient()

    def _cached_clip_path(self, clip_id: str) -> Path:
        return self.download_cache_dir / f"{clip_id}.mp4"

    def _is_cache_fresh(self, path: Path) -> bool:
        if not path.exists() or path.stat().st_size <= 1024 * 1024:
            return False
        ttl_seconds = max(0, int(settings.download_cache_ttl_hours)) * 3600
        if ttl_seconds == 0:
            return True
        age = time.time() - path.stat().st_mtime
        return age <= ttl_seconds

    def _try_restore_download_cache(self, url: str, output_path: Path) -> bool:
        if not settings.download_cache_enabled:
            return False
        clip_id = self.extract_video_id(url)
        if not clip_id:
            return False
        cached = self._cached_clip_path(clip_id)
        if not self._is_cache_fresh(cached):
            return False
        shutil.copy2(cached, output_path)
        logger.info(f"Download cache hit: {clip_id}")
        return True

    def _store_download_cache(self, url: str, source_path: Path) -> None:
        if not settings.download_cache_enabled:
            return
        clip_id = self.extract_video_id(url)
        if not clip_id or not source_path.exists():
            return
        cached = self._cached_clip_path(clip_id)
        try:
            shutil.copy2(source_path, cached)
        except Exception as e:
            logger.warning(f"Download cache store failed for {clip_id}: {e}")

    # Phase 1: _safe_decode removed (now in YtdlpClient)
    
    async def find_clean_clip(self, movie_title: str, allow_trailer: bool = False, tmdb_id: int = None) -> str:
        """
        Find a clean movie clip from trusted channels

        Args:
            movie_title: Name of the movie
            allow_trailer: Whether to allow fallback to trailer
            tmdb_id: Optional TMDB ID for direct trailer lookup

        Returns:
            YouTube URL of the clip
        """
        channel = random.choice(self.clip_channels)
        query = f"{movie_title} movie scene {channel}"
        logger.info(f"Searching for clean clip on trusted source: {query}")

        try:
            # Fetch extra results to allow for filtering
            clips = await self.clip_repo.search_clips(
                query=query,
                max_results=int(settings.clip_trusted_search_max_results) * 2,
                trusted_uploaders=self.clip_channels,
            )
            
            valid_clips = []
            if clips:
                keywords = [k.lower() for k in movie_title.split() if len(k) > 2]
                for c in clips:
                    if self._is_title_relevant(movie_title, c.title):
                        valid_clips.append(c)
                    else:
                        logger.warning(f"Trusted search rejected irrelevant clip: '{c.title}' (Expected: '{movie_title}')")

            # Sort by view_count (highest first) and pick from top 3 most popular
            if valid_clips:
                clips_sorted = sorted(valid_clips, key=lambda c: getattr(c, 'view_count', 0), reverse=True)
                selected = self.clip_selector.select_random_clip(clips_sorted[:3])
            else:
                selected = None

            if selected:
                logger.success(f"Found clean clip (Top 3 popular): {selected.url} ({selected.title})")
                return selected.url

            logger.warning(f"No trusted clip found for query: {query}. Trying fallback.")

        except Exception as e:
            logger.error(f"Error searching for clip: {e}")

        # Fallback 1: If trailers allowed and we have a TMDB ID, use official trailer
        if allow_trailer and tmdb_id:
            logger.info(f"Clip search failed. Using TMDB ID {tmdb_id} to find official trailer...")
            try:
                trailer_url = await self.tmdb.get_trailer_url(tmdb_id)
                if trailer_url:
                    logger.success(f"Found official trailer via TMDB: {trailer_url}")
                    return trailer_url
            except Exception as e:
                logger.warning(f"Failed to get trailer via TMDB ID: {e}. Falling further back.")

        # Fallback 2: Broader search without channel filter
        return await self.find_clean_clip_fallback(movie_title, allow_trailer=allow_trailer)


    async def _get_channel_entries(self, channel_url: str, max_videos: int = None) -> list[dict]:
        """
        Fetch recent videos from a channel using yt-dlp (flat playlist).

        Phase 1: Now uses YtdlpClient (async wrapper)
        Returns list of entries with id/title.
        """
        if max_videos is None:
            max_videos = int(settings.clip_channel_fetch_max_videos)
        videos = await self.ytdlp.list_channel_videos(channel_url, max_videos)

        # Apply filtering (blacklist, shorts, etc.)
        blacklist = ["interview", "featurette", "behind the scenes", "junket", "red carpet",
                     "premiere", "cast", "q&a", "panel", "press", "exclusive",
                     "concept trailer", "fan trailer", "fake trailer", "ai trailer",
                     "opening credits", "end credits", "title sequence", "intro hd",
                     "recap", "previously on", "credits scene", "opening scene hd"]

        cleaned = []
        for video in videos:
            vid = video.get("id", "")
            title = video.get("title", "").strip()

            if not vid or not title:
                continue

            # Skip obvious Shorts to favor longer clips
            if "#shorts" in title.lower():
                continue

            # Skip interviews/featurettes
            title_lower = title.lower()
            if any(term in title_lower for term in blacklist):
                logger.debug(f"Skipping channel entry (blacklisted type): {title}")
                continue

            # Filter to valid 11-char YouTube video IDs
            if not self._is_video_id(str(vid)):
                continue

            cleaned.append({"id": vid, "title": title})

        return cleaned

    @staticmethod
    def _is_video_id(value: str) -> bool:
        return bool(re.fullmatch(r"[A-Za-z0-9_-]{11}", value))

    @classmethod
    def extract_video_id(cls, value: str) -> str:
        """
        Extract a YouTube video ID from a URL or raw ID.
        Returns empty string if no valid ID is found.
        """
        if not value:
            return ""
        value = value.strip()
        if cls._is_video_id(value):
            return value

        try:
            parsed = urlparse(value)
        except Exception:
            parsed = None

        if parsed:
            host = (parsed.netloc or "").lower()
            path = (parsed.path or "").strip("/")

            # youtu.be/<id>
            if host.endswith("youtu.be") and path:
                candidate = path.split("/", 1)[0]
                if cls._is_video_id(candidate):
                    return candidate

            # youtube.com/watch?v=<id>
            qs = parse_qs(parsed.query or "")
            if "v" in qs and qs["v"]:
                candidate = qs["v"][0]
                if cls._is_video_id(candidate):
                    return candidate

            # youtube.com/shorts/<id> or /embed/<id> or /v/<id>
            for prefix in ("shorts", "embed", "v"):
                if path.startswith(f"{prefix}/"):
                    candidate = path.split("/", 2)[1]
                    if cls._is_video_id(candidate):
                        return candidate

        # Fallback: find any 11-char ID in the string
        match = re.search(r"([A-Za-z0-9_-]{11})", value)
        return match.group(1) if match else ""

    def get_clip_info(self, url: str) -> dict:
        """
        Fetch basic clip info (title, id, uploader) for a specific URL.
        """
        cmd = [
            "yt-dlp",
            "--js-runtimes", "node",
            "-J",
            "--no-playlist",
            url,
        ]
        timeout_setting = int(settings.ytdlp_timeout_sec)
        timeout = None if timeout_setting <= 0 else timeout_setting
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"yt-dlp info timeout after {timeout_setting}s for {url}")

        if result.returncode != 0 or not result.stdout:
            raise RuntimeError(f"yt-dlp info failed for {url}: {result.stderr}")

        data = json.loads(result.stdout)
        title = (data.get("title") or "").strip()
        video_id = data.get("id") or data.get("display_id") or ""
        if not self._is_video_id(video_id):
            extracted = self.extract_video_id(url)
            if extracted:
                video_id = extracted
        uploader = (data.get("uploader") or data.get("channel") or "").strip()
        channel_url = self.normalize_channel_to_url(uploader)

        movie_title = self._extract_movie_title(title) or title
        return {
            "url": url,
            "title": title,
            "movie_title": movie_title,
            "channel": channel_url or uploader or "",
            "uploader": uploader or "",
            "id": video_id,
        }

    @staticmethod
    def _normalize_key(value: str) -> str:
        if not value:
            return ""
        return re.sub(r"[^a-z0-9]", "", value.lower())

    def normalize_channel_to_url(self, value: str) -> str:
        """
        Map uploader/channel text or URL to configured canonical channel URL.
        Returns empty string if no reliable mapping exists.
        """
        if not value:
            return ""

        raw = value.strip()
        urls = list(self.clip_channel_urls or [])

        if raw.startswith(("http://", "https://")):
            # Canonicalize known URLs by handle/name match
            raw_norm = self._normalize_key(raw)
            for u in urls:
                if raw_norm == self._normalize_key(u):
                    return u
            # Unknown URL
            return ""

        # 1) Alias map exact/contains
        raw_norm = self._normalize_key(raw)
        for alias, url in self.clip_channel_aliases.items():
            if self._normalize_key(alias) == raw_norm:
                return url
        for alias, url in self.clip_channel_aliases.items():
            alias_norm = self._normalize_key(alias)
            if alias_norm and alias_norm in raw_norm:
                return url

        # 2) Match against configured channel handles
        for u in urls:
            # e.g. https://www.youtube.com/@movieclips/videos -> movieclips
            handle = ""
            m = re.search(r"/@([^/]+)/videos", u, re.IGNORECASE)
            if m:
                handle = m.group(1)
            handle_norm = self._normalize_key(handle)
            if handle_norm and (handle_norm == raw_norm or handle_norm in raw_norm or raw_norm in handle_norm):
                return u

        return ""

    @staticmethod
    def _extract_movie_title(clip_title: str) -> str:
        # Kept for backward compatibility; prefer domain TitleParser in active flow.
        parser = TitleParser()
        return parser.parse(clip_title)

    async def pick_random_channel_clip(
        self,
        max_videos: int = None,
        excluded_urls: list[str] | None = None,
        excluded_video_ids: list[str] | None = None,
    ) -> dict:
        """
        Pick a random clip from the configured channels.
        Returns dict with url/title/movie_title/channel.
        """
        channel_urls = list(self.clip_channel_urls or [])
        if not channel_urls:
            raise RuntimeError("No clip channels configured")
        channels = []
        for url in channel_urls:
            base_weight = max(
                float(settings.clip_selector_min_weight_fallback),
                float(settings.movie_clip_channel_weights.get(url, 1.0)),
            )
            adjustment = self.channel_quality_registry.get_selection_adjustment(url, base_weight)
            if adjustment.get("blacklisted"):
                logger.warning(
                    f"Channel auto-blacklisted (quality={adjustment.get('quality_score', 0.0):.2f}): {url}"
                )
                continue

            effective_weight = float(adjustment.get("effective_weight", base_weight))
            if effective_weight != base_weight:
                logger.info(
                    f"Channel weight adjusted: {url} base={base_weight:.2f} -> effective={effective_weight:.2f} "
                    f"(quality={adjustment.get('quality_score', 0.0):.2f})"
                )

            channels.append(
                Channel(
                    url=url,
                    name=url.split("/")[-2] if "/" in url else url,
                    weight=max(float(settings.clip_selector_min_weight_fallback), effective_weight),
                )
            )

        if not channels:
            logger.warning("All channels are currently blacklisted. Falling back to base channel weights.")
            channels = [
                Channel(
                    url=url,
                    name=url.split("/")[-2] if "/" in url else url,
                    weight=max(
                        float(settings.clip_selector_min_weight_fallback),
                        float(settings.movie_clip_channel_weights.get(url, 1.0)),
                    ),
                )
                for url in channel_urls
            ]

        if max_videos is None:
            max_videos = int(settings.clip_channel_fetch_max_videos)

        request = SelectClipRequest(
            channels=channels,
            max_videos_per_channel=max_videos,
            fallback_last_urls=list(settings.movie_clip_channels_fallback_last),
            selection_top_k=max(1, int(settings.clip_selection_top_k)),
            exploration_rate=max(0.0, min(1.0, float(settings.clip_selection_exploration_rate))),
            excluded_urls=list(excluded_urls or []),
            excluded_video_ids=list(excluded_video_ids or []),
        )
        response = await self.select_clip_use_case.execute(request)
        clip = response.clip

        logger.success(f"Selected clip (use-case): {clip.title} ({clip.url})")
        return {
            "url": clip.url,
            "title": clip.title,
            "movie_title": clip.movie_title or clip.title,
            "channel": (response.source_channel.url if response.source_channel else clip.channel),
            "id": clip.video_id,
        }

    def _weighted_shuffle_channels(self, channels: list[str]) -> list[str]:
        """
        Weighted shuffle without replacement using Efraimidis-Spirakis.
        Higher weight => earlier expected position.
        """
        if not channels:
            return []
        items = []
        for c in channels:
            w = float(settings.movie_clip_channel_weights.get(c, 1.0))
            if w <= 0:
                w = float(settings.clip_selector_min_weight_fallback)
            key = -math.log(random.random()) / w
            items.append((key, c))
        items.sort(key=lambda x: x[0])
        return [c for _, c in items]

    async def find_clean_clip_fallback(self, movie_title: str, allow_trailer: bool = False, tmdb_id: int = None) -> str:
        """
        Fallback search if specific channel search fails

        Phase 1: Now uses YtdlpClient.search_videos()
        """
        # If we have a TMDB ID and trailers are allowed, try that FIRST in fallback too
        if allow_trailer and tmdb_id:
             logger.info(f"Fallback: Using TMDB ID {tmdb_id} to find official trailer directly...")
             try:
                 trailer_url = await self.tmdb.get_trailer_url(tmdb_id)
                 if trailer_url:
                     logger.success(f"Found official trailer via TMDB: {trailer_url}")
                     return trailer_url
             except Exception as e:
                 logger.warning(f"Failed to get trailer via TMDB ID in fallback: {e}")

        query = f"{movie_title} best movie scenes"
        logger.info(f"Falling back to general search with trusted filter: {query}")

        # Define blacklist to avoid interviews/featurettes/fake trailers
        blacklist = [
            "interview", "featurette", "behind the scenes", "junket", "red carpet",
            "premiere", "cast", "q&a", "panel", "press", "exclusive",
            "concept trailer", "fan trailer", "fake trailer", "ai trailer",
            "season", "episode", "preview", "full movie", "teaser trailer",
            "opening credits", "end credits", "title sequence", "intro hd",
            "recap", "previously on", "credits scene"
        ]

        try:
            # Use YtdlpClient for search
            results = await self.ytdlp.search_videos(
                query,
                max_results=int(settings.clip_fallback_search_max_results),
            )

            if not results:
                logger.warning("No search results found")
                return None

            trusted_keywords = [k.lower() for k in self.clip_channels]

            # Filter by trusted uploader + blacklist
            for video in results:
                v_id = video.get("id", "")
                uploader = video.get("uploader", "")
                title = video.get("title", "")

                # Check for blacklist in title
                if any(term in title.lower() for term in blacklist):
                    continue

                if any(k in uploader.lower() for k in trusted_keywords):
                    if self._is_title_relevant(movie_title, title):
                        url = f"https://youtu.be/{v_id}"
                        logger.success(f"Found trusted clip in fallback: {url} ({uploader}) - {title}")
                        return url
                    else:
                        logger.warning(f"Fallback rejected irrelevant trusted clip: '{title}' (Expected: '{movie_title}')")

            logger.warning(f"No trusted clip channel found in fallback search for '{movie_title}'. Safely returning None to prevent mismatch.")
            return None

        except Exception as e:
            logger.error(f"Fallback search error: {e}")
            return None

        # Phase 2: Explicit Trailer Fallback (if enabled for Trends)
        if allow_trailer:
            logger.info("Fallback: No clips found. Searching for TRAILER as last resort...")
            try:
                # Search for official trailer
                query = f"{movie_title} official trailer"
                results = await self.ytdlp.search_videos(
                    query,
                    max_results=3,
                )
                
                if results:
                    v_id = results[0].get("id", "")
                    title = results[0].get("title", "")
                    logger.success(f"Found TRAILER fallback: {v_id} ({title})")
                    return f"https://youtu.be/{v_id}"
                
            except Exception as e:
                logger.error(f"Trailer fallback search error: {e}")
        
        return None

    def download_trailer(self, url: str, min_height: int = None, output_path: Path = None) -> Path:
        """
        Download trailer with quality guarantee

        Synchronous compatibility entrypoint.
        Uses sync yt-dlp client path (no asyncio.run).
        """
        if min_height is None:
            min_height = int(settings.clip_download_min_height)
        if output_path is None:
            output_path = self.data_dir / "trailer.mp4"

        if self._try_restore_download_cache(url, output_path):
            duration = get_video_duration(output_path)
            logger.success(f"Trailer restored from cache: {output_path} ({duration:.1f}s)")
            return output_path

        logger.info(f"Downloading trailer (sync, min {min_height}p) from: {url}")
        quality_chain = self._build_quality_chain(min_height)
        last_quality_err: Exception | None = None

        for quality in quality_chain:
            try:
                self.ytdlp.download_video_sync(
                    url=url,
                    output_path=output_path,
                    quality=quality,
                    format_preference="mp4",
                )
                self._store_download_cache(url, output_path)
                duration = get_video_duration(output_path)
                logger.success(f"Trailer downloaded: {output_path} ({duration:.1f}s)")
                return output_path
            except (QualityNotAvailableError, FormatNotAvailableError) as e:
                last_quality_err = e
                logger.warning(f"Quality '{quality}' unavailable for {url}. Trying next fallback...")
                continue
            except VideoUnavailableError as e:
                raise ContentQualityError(
                    f"Clip unavailable for download: {url}",
                    code="CLIP_UNAVAILABLE",
                    reason=str(e),
                )
            except AgeRestrictedError as e:
                raise ContentQualityError(
                    f"Clip age-restricted: {url}",
                    code="CLIP_AGE_RESTRICTED",
                    reason=str(e),
                )
            except NetworkTimeoutError as e:
                raise TransientError(
                    f"Network timeout while downloading clip: {url}",
                    code="CLIP_NETWORK_TIMEOUT",
                    reason=str(e),
                )
            except YtdlpError as e:
                raise TransientError(
                    f"yt-dlp transient failure while downloading clip: {url}",
                    code="CLIP_DOWNLOAD_ERROR",
                    reason=str(e),
                )
            except Exception as e:
                raise TransientError(
                    f"Unexpected clip download failure: {url}",
                    code="CLIP_DOWNLOAD_UNKNOWN",
                    reason=str(e),
                )

        raise ContentQualityError(
            f"No suitable quality found for clip: {url}",
            code="CLIP_QUALITY_EXHAUSTED",
            reason=str(last_quality_err) if last_quality_err else "No quality matched",
        )

    async def _download_trailer_async(self, url: str, min_height: int, output_path: Path) -> Path:
        """
        Async implementation of download_trailer

        Phase 1: Uses YtdlpClient with structured error handling and retry logic
        """
        if self._try_restore_download_cache(url, output_path):
            duration = get_video_duration(output_path)
            logger.success(f"Trailer restored from cache: {output_path} ({duration:.1f}s)")
            return output_path

        logger.info(f"Downloading trailer (min {min_height}p) from: {url}")
        quality_chain = self._build_quality_chain(min_height)
        last_quality_err: Exception | None = None

        for quality in quality_chain:
            try:
                await self.ytdlp.download_video(
                    url=url,
                    output_path=output_path,
                    quality=quality,
                    format_preference="mp4"
                )
                self._store_download_cache(url, output_path)
                duration = get_video_duration(output_path)
                logger.success(f"Trailer downloaded: {output_path} ({duration:.1f}s)")
                return output_path
            except (QualityNotAvailableError, FormatNotAvailableError) as e:
                last_quality_err = e
                logger.warning(f"Quality '{quality}' unavailable for {url}. Trying next fallback...")
                continue
            except VideoUnavailableError as e:
                raise ContentQualityError(
                    f"Clip unavailable for download: {url}",
                    code="CLIP_UNAVAILABLE",
                    reason=str(e),
                )
            except AgeRestrictedError as e:
                raise ContentQualityError(
                    f"Clip age-restricted: {url}",
                    code="CLIP_AGE_RESTRICTED",
                    reason=str(e),
                )
            except NetworkTimeoutError as e:
                raise TransientError(
                    f"Network timeout while downloading clip: {url}",
                    code="CLIP_NETWORK_TIMEOUT",
                    reason=str(e),
                )
            except YtdlpError as e:
                raise TransientError(
                    f"yt-dlp transient failure while downloading clip: {url}",
                    code="CLIP_DOWNLOAD_ERROR",
                    reason=str(e),
                )
            except Exception as e:
                raise TransientError(
                    f"Unexpected clip download failure: {url}",
                    code="CLIP_DOWNLOAD_UNKNOWN",
                    reason=str(e),
                )

        raise ContentQualityError(
            f"No suitable quality found for clip: {url}",
            code="CLIP_QUALITY_EXHAUSTED",
            reason=str(last_quality_err) if last_quality_err else "No quality matched",
        )

    def _build_quality_chain(self, min_height: int) -> list[str]:
        """
        Build ordered quality fallback chain.
        Example: min_height=1080 and chain [1080,720,480] => ['1080p'].
        """
        unique = []
        for q in settings.clip_quality_fallback_chain:
            try:
                q_i = int(q)
            except Exception:
                continue
            if q_i <= 0:
                continue
            if min_height > 0 and q_i < int(min_height):
                continue
            if q_i not in unique:
                unique.append(q_i)

        if min_height > 0 and min_height not in unique:
            unique.append(int(min_height))

        unique = sorted(unique, reverse=True)
        chain = [f"{q}p" for q in unique]

        # "best" can resolve to < min_height; only allow when no minimum is enforced.
        if min_height <= 0 and settings.clip_quality_allow_best_fallback and "best" not in chain:
            chain.append("best")
        return chain

    def get_duration(self, video_path: Path) -> float:
        """Get video duration"""
        duration = get_video_duration(video_path)
        logger.info(f"Video duration: {duration:.2f}s")
        return duration
    
    def _is_title_relevant(self, movie_title: str, video_title: str) -> bool:
        """
        Check if the video title is actually relevant to the movie title.
        Prevents mismatch like searching for 'Ip Man' and getting 'Spider-Man'.
        """
        if not movie_title or not video_title:
            return False
            
        m_title = movie_title.lower()
        v_title = video_title.lower()
        
        # Remove year and common junk
        m_clean = re.sub(r"\(?\d{4}\)?", "", m_title).strip()
        # Also remove numbers (sequels)
        m_clean = re.sub(r"\b\d+\b", "", m_clean).strip()
        
        stop_words = {"the", "and", "for", "with", "from", "part", "movie", "scene", "clip",
                      "film", "full", "hd", "4k", "uhd", "trailer", "official"}
        
        m_words = [w for w in re.findall(r"\w+", m_clean) if len(w) >= 2 and w not in stop_words]
        
        if not m_words:
            return re.search(rf"\b{re.escape(m_clean)}\b", v_title) is not None
            
        v_words = set(re.findall(r"\w+", v_title))
        matches = sum(1 for w in m_words if w in v_words)
        
        # For 1-2 word titles, require ALL words to match
        if len(m_words) <= 2:
            return matches == len(m_words)
        
        # For 3+ word titles, require >= 60% match
        return matches / len(m_words) >= 0.6
    
    @staticmethod
    def score_clip_energy(video_path: Path, sample_count: int = None) -> float:
        """
        Score clip motion energy using frame differencing.

        Returns a value from 0.0 (fully static) to 1.0 (highly dynamic).
        A mean absolute diff of ~30 pixel units maps to 1.0; values are capped there.
        """
        import cv2
        import numpy as np

        if sample_count is None:
            sample_count = int(getattr(settings, "clip_energy_sample_count", 30))

        cap = cv2.VideoCapture(str(video_path))
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

        if total_frames < 2:
            cap.release()
            return 0.5  # Unknown — treat as medium energy

        step = max(1, total_frames // sample_count)
        diffs = []
        prev_gray = None

        for i in range(0, min(total_frames - 1, sample_count * step), step):
            cap.set(cv2.CAP_PROP_POS_FRAMES, i)
            ret, frame = cap.read()
            if not ret:
                continue
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            gray = cv2.resize(gray, (160, 90))
            if prev_gray is not None:
                diff = float(np.mean(np.abs(gray.astype(float) - prev_gray.astype(float))))
                diffs.append(diff)
            prev_gray = gray

        cap.release()

        if not diffs:
            return 0.5

        mean_diff = float(np.mean(diffs))
        # Normalize: diff ~30 → score 1.0 (high action); <6 → nearly static
        score = min(mean_diff / 30.0, 1.0)
        return score

    def render_video(
        self,
        video_path: Path,
        audio_path: Path,
        subtitle_path: Path,
        segments: list[tuple[float, float]],
        output_path: Path = None,
        sentence_mode_success: bool = False,
        session_id: str = None,
    ) -> Path:
        """
        Consolidated High Fidelity Rendering (Single-Pass)
        """
        if output_path is None:
            from datetime import datetime
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            # Use session_id to prevent collision in parallel runs
            prefix = f"short_{timestamp}"
            if session_id:
                output_path = self.output_dir / f"{prefix}_{session_id}.mp4"
            else:
                output_path = self.output_dir / f"{prefix}.mp4"

        # Score clip energy to decide whether Ken Burns zoom is needed
        apply_ken_burns = False
        if getattr(settings, "clip_energy_ken_burns_enabled", True):
            try:
                energy = self.score_clip_energy(video_path)
                threshold = float(getattr(settings, "clip_energy_threshold", 0.20))
                logger.info(f"Clip energy score: {energy:.3f} (threshold: {threshold})")
                if energy < threshold:
                    logger.info("Low-energy clip detected — Ken Burns zoom will be applied")
                    apply_ken_burns = True
            except Exception as e:
                logger.warning(f"Clip energy scoring failed: {e}")

        logger.info(f"Rendering high-fidelity short from {len(segments)} segments...")

        render_final_video(
            video_path=video_path,
            audio_path=audio_path,
            subtitle_path=subtitle_path,
            output_path=output_path,
            segments=segments,
            width=settings.video_width,
            height=settings.video_height,
            preset=settings.video_quality,
            use_sentence_transitions=sentence_mode_success,
            apply_ken_burns=apply_ken_burns,
        )

        logger.success(f"Final video created: {output_path}")
        return output_path
