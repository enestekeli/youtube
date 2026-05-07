"""Download clip use case"""
from loguru import logger

from domain.repositories import ClipRepository
from infrastructure.repositories.youtube_clip_repository import QualityNotAvailableError
from application.dto import DownloadClipRequest, DownloadClipResponse
from utils.failure_tracker import FailureTracker, FailureType
from config.settings import settings


class DownloadClipUseCase:
    """
    Use case: Download a clip with quality fallback

    Workflow:
    1. Check blacklist
    2. Try download with requested quality
    3. If quality not available, try lower quality
    4. Track failures
    5. Return downloaded clip
    """

    def __init__(
        self,
        clip_repository: ClipRepository,
        failure_tracker: FailureTracker
    ):
        """
        Initialize use case

        Args:
            clip_repository: Repository for clip operations
            failure_tracker: Tracker for failed downloads
        """
        self.clip_repo = clip_repository
        self.failure_tracker = failure_tracker

    async def execute(
        self,
        request: DownloadClipRequest
    ) -> DownloadClipResponse:
        """
        Execute clip download with retry and fallback logic

        Args:
            request: Download request

        Returns:
            DownloadClipResponse with downloaded clip

        Raises:
            ClipBlacklistedError: If clip is blacklisted
            MaxRetriesExceededError: If all retries failed
        """
        clip = request.clip
        quality = request.quality

        # Check if clip is blacklisted
        if self.failure_tracker.is_exhausted(clip.url, FailureType.CLIP_UNAVAILABLE):
            raise ClipBlacklistedError(f"Clip blacklisted: {clip.url}")

        logger.info(f"Downloading clip: {clip.url} ({quality})")

        # Attempt download with quality fallback
        max_attempts = int(settings.clip_download_use_case_max_attempts)
        current_quality = quality

        for attempt in range(max_attempts):
            try:
                downloaded_clip = await self.clip_repo.download_clip(
                    clip=clip,
                    quality=current_quality,
                    output_path=request.output_path
                )

                logger.success(f"Downloaded: {clip.url} ({current_quality})")

                return DownloadClipResponse(
                    clip=downloaded_clip,
                    actual_quality=current_quality
                )

            except QualityNotAvailableError as e:
                logger.warning(f"Quality {current_quality} not available: {e}")

                # Try lower quality
                try:
                    current_quality = current_quality.lower_quality()
                    logger.info(f"Falling back to {current_quality}")
                    continue
                except ValueError:
                    # Already at lowest quality
                    self.failure_tracker.log_failure(
                        clip.url,
                        FailureType.CLIP_UNAVAILABLE
                    )
                    raise

            except Exception as e:
                logger.error(f"Download attempt {attempt + 1} failed: {e}")

                if attempt < max_attempts - 1:
                    # Retry
                    continue
                else:
                    # All retries exhausted
                    self.failure_tracker.log_failure(
                        clip.url,
                        FailureType.CLIP_UNAVAILABLE
                    )
                    raise MaxRetriesExceededError(f"Failed after {max_attempts} attempts")

        # Should not reach here
        raise MaxRetriesExceededError("Download failed unexpectedly")


class ClipBlacklistedError(Exception):
    """Clip is blacklisted due to repeated failures"""
    pass


class MaxRetriesExceededError(Exception):
    """Maximum retry attempts exceeded"""
    pass
