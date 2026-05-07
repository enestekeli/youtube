"""
yt-dlp async client wrapper
Provides structured error handling and async subprocess management
"""
import asyncio
import subprocess
import time
from pathlib import Path
from typing import List, Dict, Optional
from loguru import logger
from config.settings import settings


# ============================================================================
# Structured Error Hierarchy
# ============================================================================

class YtdlpError(Exception):
    """Base yt-dlp error"""
    retryable: bool = False
    fallback_action: Optional[str] = None


class VideoUnavailableError(YtdlpError):
    """Video deleted, private, or geo-blocked"""
    retryable = False
    fallback_action = "SELECT_DIFFERENT_CLIP"


class QualityNotAvailableError(YtdlpError):
    """Requested quality not available"""
    retryable = True
    fallback_action = "LOWER_QUALITY"


class NetworkTimeoutError(YtdlpError):
    """Network timeout or slow connection"""
    retryable = True
    fallback_action = "RETRY_SAME"


class AgeRestrictedError(YtdlpError):
    """Age-restricted content"""
    retryable = False
    fallback_action = "USE_COOKIES"


class FormatNotAvailableError(YtdlpError):
    """Format merge failed or not available"""
    retryable = True
    fallback_action = "DIFFERENT_FORMAT"


# ============================================================================
# Async yt-dlp Client
# ============================================================================

class YtdlpClient:
    """
    Async wrapper for yt-dlp command-line tool.

    Features:
    - Non-blocking subprocess execution
    - Structured error classification
    - Timeout management
    - Automatic retry hints

    Example:
        client = YtdlpClient(timeout=120)
        videos = await client.list_channel_videos(channel_url)
        await client.download_video(url, output_path, quality="1080p")
    """

    def __init__(self, timeout: int = None):
        """
        Initialize yt-dlp client

        Args:
            timeout: Maximum seconds to wait for command completion
        """
        from collections import OrderedDict

        if timeout is None:
            timeout = int(settings.ytdlp_timeout_sec)
        # <= 0 means "no timeout"
        self.timeout = None if int(timeout) <= 0 else int(timeout)
        self.cache_ttl_sec = int(settings.clip_channel_cache_ttl_sec)
        self.cache_max_entries = int(settings.clip_channel_cache_max_entries)
        # Use OrderedDict for O(1) LRU eviction instead of O(n) min() search
        self._channel_cache: OrderedDict[str, tuple[float, List[Dict[str, str]]]] = OrderedDict()

    @staticmethod
    def _base_cmd() -> List[str]:
        """
        Shared yt-dlp args.

        Video downloads need an explicit JS runtime on current yt-dlp builds,
        otherwise YouTube extraction can fail before format resolution starts.
        """
        cmd = [
            "yt-dlp",
            "--js-runtimes", "node",
        ]
        
        # Add cookies from file if provided or if cookies.txt exists in root
        cookies_file = getattr(settings, "ytdlp_cookies_file", "")
        if not cookies_file and Path("cookies.txt").exists():
            cookies_file = "cookies.txt"
            
        if cookies_file:
            cookies_path = Path(cookies_file)
            if cookies_path.exists():
                cmd += ["--cookies", str(cookies_path)]
                logger.debug(f"yt-dlp: Using cookies from file: {cookies_path}")
            else:
                if getattr(settings, "ytdlp_cookies_file", ""): # Only warn if explicitly set
                    logger.warning(f"yt-dlp: Cookies file not found: {cookies_path}")
        
        # Add cookies from browser if provided (fallback or override)
        elif getattr(settings, "ytdlp_cookies_browser", ""):
            cmd += ["--cookies-from-browser", settings.ytdlp_cookies_browser]
            logger.debug(f"yt-dlp: Using cookies from browser: {settings.ytdlp_cookies_browser}")
            
        return cmd

    # ========================================================================
    # Public API
    # ========================================================================

    async def list_channel_videos(
        self,
        channel_url: str,
        max_videos: int = None
    ) -> List[Dict[str, str]]:
        """
        List videos from a YouTube channel

        Args:
            channel_url: Channel URL (e.g., @Movieclips)
            max_videos: Maximum number of videos to fetch

        Returns:
            List of dicts with 'id' and 'title' keys

        Raises:
            NetworkTimeoutError: If command times out
            YtdlpError: If yt-dlp fails
        """
        if max_videos is None:
            max_videos = int(settings.clip_channel_fetch_max_videos)
        cache_key = f"{channel_url}|{max_videos}"
        now = time.time()
        if cache_key in self._channel_cache:
            ts, cached = self._channel_cache[cache_key]
            if (now - ts) < self.cache_ttl_sec:
                logger.debug(f"Channel cache hit: {channel_url}")
                return [dict(v) for v in cached]
            del self._channel_cache[cache_key]

        cmd = self._base_cmd() + [
            "--print", "%(id)s|%(title)s",
            "--flat-playlist",
            "--playlist-end", str(max_videos),
            channel_url
        ]

        logger.debug(f"Listing channel videos: {channel_url} (max: {max_videos})")

        try:
            stdout = await self._run_command(cmd)
        except asyncio.TimeoutError:
            raise NetworkTimeoutError(
                f"yt-dlp timeout listing channel: {channel_url}"
            )

        # Parse output: "VIDEO_ID|Title"
        videos = []
        for line in stdout.strip().split("\n"):
            if not line or "|" not in line:
                continue

            parts = line.split("|", 1)
            if len(parts) == 2:
                video_id, title = parts
                videos.append({
                    "id": video_id.strip(),
                    "title": title.strip()
                })

        logger.debug(f"Found {len(videos)} videos from {channel_url}")
        self._channel_cache[cache_key] = (now, [dict(v) for v in videos])

        # O(1) LRU eviction with OrderedDict (remove oldest = first inserted)
        if len(self._channel_cache) > self.cache_max_entries:
            self._channel_cache.popitem(last=False)  # Remove oldest (FIFO)

        return videos

    async def download_video(
        self,
        url: str,
        output_path: Path,
        quality: str = "1080p",
        format_preference: str = "mp4"
    ) -> None:
        """
        Download video with specified quality

        Args:
            url: Video URL
            output_path: Where to save the video
            quality: Target quality (e.g., "1080p", "720p", "best")
            format_preference: Output format (default: mp4)

        Raises:
            VideoUnavailableError: Video deleted/private/geo-blocked
            QualityNotAvailableError: Requested quality not available
            AgeRestrictedError: Age-restricted content
            NetworkTimeoutError: Download timeout
            YtdlpError: Generic yt-dlp error
        """
        # Build format string
        # IMPORTANT: YouTube "best" selector only picks pre-muxed streams (max 720p).
        # Always use split video+audio to guarantee at least 1080p quality.
        # NOTE: No --extractor-args or --cookies-from-browser; public content works without auth.
        if quality == "best":
            format_str = (
                "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best"
            )
        else:
            height = quality.rstrip("p")  # "1080p" → "1080"
            format_str = (
                f"bestvideo[height>={height}][ext=mp4]+bestaudio[ext=m4a]"
                f"/bestvideo[height>={height}]+bestaudio"
                f"/bestvideo[height>=1080][ext=mp4]+bestaudio[ext=m4a]"
                f"/bestvideo[height>=1080]+bestaudio"
                f"/bestvideo[ext=mp4]+bestaudio[ext=m4a]"
                f"/bestvideo+bestaudio"
            )

        cmd = self._base_cmd() + [
            "-f", format_str,
            "--merge-output-format", format_preference,
            url,
            "-o", str(output_path)
        ]

        logger.info(f"Downloading video: {url} (quality: {quality})")

        try:
            await self._run_command(cmd)
            logger.success(f"Downloaded: {output_path}")
        except asyncio.TimeoutError:
            raise NetworkTimeoutError(f"yt-dlp timeout downloading: {url}")

    def download_video_sync(
        self,
        url: str,
        output_path: Path,
        quality: str = "1080p",
        format_preference: str = "mp4"
    ) -> None:
        """
        Synchronous variant for legacy sync callers.
        Avoids asyncio.run() usage in upper layers.
        """
        if quality == "best":
            format_str = (
                "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best"
            )
        else:
            height = quality.rstrip("p")
            format_str = (
                f"bestvideo[height>={height}][ext=mp4]+bestaudio[ext=m4a]"
                f"/bestvideo[height>={height}]+bestaudio"
                f"/bestvideo[height>=1080][ext=mp4]+bestaudio[ext=m4a]"
                f"/bestvideo[height>=1080]+bestaudio"
                f"/bestvideo[ext=mp4]+bestaudio[ext=m4a]"
                f"/bestvideo+bestaudio"
            )

        cmd = self._base_cmd() + [
            "-f", format_str,
            "--merge-output-format", format_preference,
            url,
            "-o", str(output_path)
        ]

        logger.info(f"Downloading video (sync): {url} (quality: {quality})")
        self._run_command_sync(cmd)
        logger.success(f"Downloaded: {output_path}")

    async def search_videos(
        self,
        query: str,
        max_results: int = None
    ) -> List[Dict[str, str]]:
        """
        Search YouTube for videos

        Args:
            query: Search query
            max_results: Maximum results to return

        Returns:
            List of dicts with 'id', 'uploader', 'title' keys
        """
        if max_results is None:
            max_results = int(settings.clip_search_max_results_default)

        cmd = self._base_cmd() + [
            "--print", "%(id)s|%(uploader)s|%(title)s|%(view_count)s",
            "--flat-playlist",
            f"ytsearch{max_results}:{query}"
        ]

        logger.debug(f"Searching videos: {query}")

        try:
            stdout = await self._run_command(cmd)
        except asyncio.TimeoutError:
            raise NetworkTimeoutError(f"yt-dlp timeout searching: {query}")

        # Parse output: "ID|Uploader|Title|ViewCount"
        videos = []
        for line in stdout.strip().split("\n"):
            if not line or line.count("|") < 2:
                continue

            parts = line.split("|", 3)
            if len(parts) >= 3:
                # view_count can be 'NA' or empty string if it fails to fetch
                views = 0
                if len(parts) == 4 and parts[3].strip() and parts[3].strip().isdigit():
                    views = int(parts[3].strip())
                    
                videos.append({
                    "id": parts[0].strip(),
                    "uploader": parts[1].strip(),
                    "title": parts[2].strip(),
                    "view_count": views
                })

        logger.debug(f"Found {len(videos)} search results")
        return videos

    # ========================================================================
    # Private Helpers
    # ========================================================================

    async def _run_command(self, cmd: List[str]) -> str:
        """
        Execute yt-dlp command asynchronously

        Args:
            cmd: Command and arguments

        Returns:
            stdout as string

        Raises:
            YtdlpError: If command fails (with classified error type)
            asyncio.TimeoutError: If command times out
        """
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )

        try:
            if self.timeout is None:
                stdout, stderr = await process.communicate()
            else:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=self.timeout
                )
        except asyncio.TimeoutError:
            # Kill process on timeout
            try:
                process.kill()
                await process.wait()
            except Exception:
                pass
            raise

        # Decode output
        stdout_text = self._safe_decode(stdout)
        stderr_text = self._safe_decode(stderr)

        # Check return code
        if process.returncode != 0:
            # Classify error based on stderr content
            error = self._classify_error(stderr_text, cmd)
            logger.error(f"yt-dlp error: {error}")
            raise error

        return stdout_text

    def _run_command_sync(self, cmd: List[str]) -> str:
        """
        Execute yt-dlp command synchronously.
        Kept for explicit sync entry points only.
        """
        try:
            result = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=self.timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as e:
            raise NetworkTimeoutError(f"yt-dlp timeout (sync): {' '.join(cmd[:3])}") from e

        stdout_text = self._safe_decode(result.stdout)
        stderr_text = self._safe_decode(result.stderr)

        if result.returncode != 0:
            error = self._classify_error(stderr_text, cmd)
            logger.error(f"yt-dlp error (sync): {error}")
            raise error

        return stdout_text

    def _classify_error(self, stderr: str, cmd: List[str]) -> YtdlpError:
        """
        Classify yt-dlp error based on stderr output

        Returns appropriate exception subclass with retry hints
        """
        stderr_lower = stderr.lower()

        # Video unavailable patterns
        if any(p in stderr_lower for p in [
            "video unavailable",
            "video has been removed",
            "this video is private",
            "this video is not available"
        ]):
            return VideoUnavailableError(f"Video unavailable: {stderr[:100]}")

        # Geo-blocking
        if "not available in your country" in stderr_lower:
            return VideoUnavailableError(f"Geo-blocked: {stderr[:100]}")

        # Age restriction
        if any(p in stderr_lower for p in [
            "sign in to confirm your age",
            "age-restricted",
            "age restricted"
        ]):
            return AgeRestrictedError(f"Age-restricted: {stderr[:100]}")

        # Quality/format issues
        if any(p in stderr_lower for p in [
            "requested format not available",
            "format not available",
            "no video formats found"
        ]):
            return QualityNotAvailableError(f"Quality unavailable: {stderr[:100]}")

        # Format merge issues
        if "unable to merge" in stderr_lower or "merge" in stderr_lower:
            return FormatNotAvailableError(f"Format merge failed: {stderr[:100]}")

        # Network issues
        if any(p in stderr_lower for p in [
            "connection reset",
            "connection refused",
            "network unreachable",
            "timeout"
        ]):
            return NetworkTimeoutError(f"Network error: {stderr[:100]}")

        # Generic error
        return YtdlpError(f"yt-dlp failed: {stderr[:200]}")

    @staticmethod
    def _safe_decode(raw: bytes) -> str:
        """
        Decode bytes with fallback encodings (Windows compatibility)
        """
        if not raw:
            return ""

        for encoding in ("utf-8", "utf-8-sig", "cp1254", "cp1252", "latin1"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue

        # Last resort: replace invalid chars
        return raw.decode("utf-8", errors="replace")
