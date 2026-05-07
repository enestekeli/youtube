"""YouTube clip repository implementation"""
from pathlib import Path
from typing import List
from loguru import logger

from config.settings import settings
from domain.entities import Clip, Channel, VideoQuality
from domain.repositories import ClipRepository, RepositoryError, ClipUnavailableError
from infrastructure.clients import (
    YtdlpClient,
    VideoUnavailableError,
    QualityNotAvailableError as ClientQualityError
)
from utils.ffmpeg_wrapper import get_video_duration


class YouTubeClipRepository(ClipRepository):
    """
    YouTube implementation of ClipRepository

    Uses YtdlpClient for all YouTube operations
    """

    # Blacklist for filtering out non-scene content
    CONTENT_BLACKLIST = list(settings.clip_content_blacklist_keywords)

    def __init__(
        self,
        ytdlp_client: YtdlpClient,
        logger_instance=None
    ):
        """
        Initialize YouTube repository

        Args:
            ytdlp_client: YtdlpClient instance
            logger_instance: Optional logger (defaults to loguru)
        """
        self.ytdlp = ytdlp_client
        self.logger = logger_instance or logger

    async def get_channel_clips(
        self,
        channel: Channel,
        max_count: int = None
    ) -> List[Clip]:
        """
        Fetch clips from YouTube channel

        Args:
            channel: Channel entity
            max_count: Maximum clips to fetch

        Returns:
            List of Clip entities (filtered for quality)
        """
        self.logger.info(f"Fetching clips from channel: {channel.name or channel.url}")

        try:
            if max_count is None:
                max_count = int(settings.clip_repo_default_max_count)
            videos = await self.ytdlp.list_channel_videos(
                channel_url=channel.url,
                max_videos=max_count
            )
        except Exception as e:
            raise RepositoryError(f"Failed to fetch channel clips: {e}")

        # Convert to Clip entities with filtering
        clips = []
        for video in videos:
            # Apply content filtering
            if not self._is_valid_content(video):
                continue

            clip = Clip(
                url=f"https://youtu.be/{video['id']}",
                title=video["title"],
                movie_title=video["title"],  # Will be parsed later
                channel=channel.name or channel.url,
                video_id=video["id"],
                view_count=video.get("view_count", 0)
            )
            clips.append(clip)

        self.logger.debug(f"Found {len(clips)} valid clips from {channel.name}")
        return clips

    async def search_clips(
        self,
        query: str,
        max_results: int = None,
        trusted_uploaders: List[str] = None
    ) -> List[Clip]:
        """
        Search YouTube for clips

        Args:
            query: Search query
            max_results: Maximum results
            trusted_uploaders: Filter by these uploaders (case-insensitive keywords)

        Returns:
            List of Clip entities
        """
        self.logger.info(f"Searching clips: {query}")

        try:
            if max_results is None:
                max_results = int(settings.clip_search_max_results_default)
            videos = await self.ytdlp.search_videos(
                query=query,
                max_results=max_results
            )
        except Exception as e:
            raise RepositoryError(f"Search failed: {e}")

        # Filter by trusted uploaders if provided
        if trusted_uploaders:
            trusted_keywords = [
                "".join(c for c in u.lower() if c.isalnum())
                for u in trusted_uploaders
            ]
            filtered_videos = []
            for video in videos:
                uploader = video.get("uploader", "").lower()
                clean_uploader = "".join(c for c in uploader if c.isalnum())
                if any(keyword in clean_uploader for keyword in trusted_keywords):
                    filtered_videos.append(video)
            videos = filtered_videos

        # Convert to Clip entities
        clips = []
        for video in videos:
            if not self._is_valid_content(video):
                continue

            clip = Clip(
                url=f"https://youtu.be/{video['id']}",
                title=video["title"],
                movie_title=video["title"],  # Will be parsed later
                channel=video.get("uploader", ""),
                video_id=video["id"],
                view_count=video.get("view_count", 0)
            )
            clips.append(clip)

        self.logger.debug(f"Found {len(clips)} clips for query: {query}")
        return clips

    async def download_clip(
        self,
        clip: Clip,
        quality: VideoQuality,
        output_path: Path
    ) -> Clip:
        """
        Download clip from YouTube

        Args:
            clip: Clip to download
            quality: Target quality
            output_path: Where to save

        Returns:
            Updated Clip with local_path and duration set

        Raises:
            ClipUnavailableError: If download fails
            QualityNotAvailableError: If quality not available
        """
        self.logger.info(f"Downloading clip: {clip.url} ({quality.quality_string})")

        try:
            await self.ytdlp.download_video(
                url=clip.url,
                output_path=output_path,
                quality=quality.quality_string,
                format_preference=quality.format
            )

            # Get video duration
            duration = get_video_duration(output_path)

            # Return updated clip
            updated_clip = clip.with_local_path(output_path).with_duration(duration)
            self.logger.success(f"Downloaded: {output_path} ({duration:.1f}s)")
            return updated_clip

        except VideoUnavailableError as e:
            raise ClipUnavailableError(f"Clip unavailable: {e}")
        except ClientQualityError:
            # Let it propagate (caller handles fallback)
            raise
        except Exception as e:
            raise RepositoryError(f"Download failed: {e}")

    def _is_valid_content(self, video: dict) -> bool:
        """
        Filter out unwanted content

        Args:
            video: Video dict with 'title' key

        Returns:
            True if content is valid (scene/clip), False otherwise
        """
        title = video.get("title", "").lower()

        # Skip Shorts
        if "#shorts" in title:
            self.logger.debug(f"Skipping Short: {video.get('title')}")
            return False

        # Skip blacklisted content
        if any(term in title for term in self.CONTENT_BLACKLIST):
            self.logger.debug(f"Skipping blacklisted: {video.get('title')}")
            return False

        return True


class QualityNotAvailableError(RepositoryError):
    """Requested quality not available"""
    pass
