"""Clip repository interface (abstraction)"""
from abc import ABC, abstractmethod
from pathlib import Path
from typing import List
from domain.entities import Clip, Channel, VideoQuality
from config.settings import settings


class ClipRepository(ABC):
    """
    Abstract interface for clip data access

    Implementations:
    - YouTubeClipRepository: Fetch from YouTube
    - LocalClipRepository: Load from local files (testing)
    - CachedClipRepository: Decorator for caching

    This abstraction allows:
    1. Swapping implementations (YouTube → Vimeo)
    2. Adding caching layer
    3. Easy testing with mocks
    4. Multiple sources support
    """

    @abstractmethod
    async def get_channel_clips(
        self,
        channel: Channel,
        max_count: int = settings.clip_repo_default_max_count
    ) -> List[Clip]:
        """
        Fetch clips from a channel

        Args:
            channel: Channel entity
            max_count: Maximum clips to fetch

        Returns:
            List of Clip entities

        Raises:
            RepositoryError: If fetch fails
        """
        pass

    @abstractmethod
    async def search_clips(
        self,
        query: str,
        max_results: int = settings.clip_search_max_results_default,
        trusted_uploaders: List[str] = None
    ) -> List[Clip]:
        """
        Search for clips by query

        Args:
            query: Search query
            max_results: Maximum results
            trusted_uploaders: Filter by these uploaders

        Returns:
            List of Clip entities

        Raises:
            RepositoryError: If search fails
        """
        pass

    @abstractmethod
    async def download_clip(
        self,
        clip: Clip,
        quality: VideoQuality,
        output_path: Path
    ) -> Clip:
        """
        Download clip to local path

        Args:
            clip: Clip to download
            quality: Target quality
            output_path: Where to save

        Returns:
            Updated Clip with local_path set

        Raises:
            ClipUnavailableError: If clip cannot be downloaded
            QualityNotAvailableError: If quality not available
        """
        pass


class RepositoryError(Exception):
    """Base repository error"""
    pass


class ClipUnavailableError(RepositoryError):
    """Clip cannot be accessed"""
    pass
