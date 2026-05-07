"""
Base uploader class for all social media platforms
"""

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Dict, List, Optional
import asyncio
import re

from loguru import logger
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
    RetryError,
)

from config.settings import settings


_ACCESS_TOKEN_PATTERNS = [
    re.compile(r"(access_token=)([^&\s]+)", re.IGNORECASE),
    re.compile(r"('access_token'\s*:\s*')([^']+)(')", re.IGNORECASE),
    re.compile(r'("access_token"\s*:\s*")([^"]+)(")', re.IGNORECASE),
]


def _sanitize_secrets(text: object) -> str:
    """Redact common access-token patterns from error/log strings."""
    s = str(text)
    for pattern in _ACCESS_TOKEN_PATTERNS:
        if pattern.groups >= 3:
            s = pattern.sub(r"\1***REDACTED***\3", s)
        else:
            s = pattern.sub(r"\1***REDACTED***", s)
    return s


class UploadError(Exception):
    """Custom exception for upload failures"""

    def __init__(
        self,
        platform: str,
        reason: str,
        original: Optional[Exception] = None,
        retry_able: bool = True,
    ):
        self.platform = platform
        self.reason = reason
        self.original = original
        self.retry_able = retry_able

        safe_reason = _sanitize_secrets(reason)
        msg = f"{platform} upload failed: {safe_reason}"
        if original:
            msg += f" (Original error: {_sanitize_secrets(original)})"

        super().__init__(msg)


class AuthenticationError(UploadError):
    """Authentication/authorization failures"""

    def __init__(self, platform: str, message: str, original: Optional[Exception] = None):
        super().__init__(
            platform=platform,
            reason=f"Authentication failed: {message}",
            original=original,
            retry_able=False,  # Auth errors typically require manual intervention
        )


class RateLimitError(UploadError):
    """Rate limit or quota exceeded"""

    def __init__(self, platform: str, message: str, original: Optional[Exception] = None):
        super().__init__(
            platform=platform,
            reason=f"Rate limit exceeded: {message}",
            original=original,
            retry_able=True,  # Can retry with backoff
        )


class ValidationError(UploadError):
    """Invalid video metadata or format"""

    def __init__(self, platform: str, message: str, original: Optional[Exception] = None):
        super().__init__(
            platform=platform,
            reason=f"Validation failed: {message}",
            original=original,
            retry_able=False,  # Validation errors won't fix themselves
        )


class BaseUploader(ABC):
    """
    Abstract base class for all social media uploaders.

    Provides:
    - Unified upload interface
    - Retry logic with exponential backoff
    - Timeout management
    - Platform-specific error handling
    """

    platform: str = "unknown"  # Override in subclasses

    def __init__(self):
        self.timeout = settings.upload_timeout_sec
        self.max_retries = settings.upload_max_retries
        self.retry_delay = settings.upload_retry_delay_sec

    @abstractmethod
    async def authenticate(self) -> None:
        """
        Setup authentication (OAuth, tokens, etc.)

        Raises:
            AuthenticationError: If authentication fails
        """
        pass

    @abstractmethod
    async def _upload_impl(
        self,
        video_path: Path,
        title: str,
        description: str,
        tags: List[str],
        thumbnail_path: Optional[Path] = None,
        **kwargs
    ) -> Dict[str, str]:
        """
        Platform-specific upload implementation.

        Args:
            video_path: Path to video file
            title: Video title
            description: Video description
            tags: List of tags/hashtags
            thumbnail_path: Optional thumbnail image
            **kwargs: Platform-specific options

        Returns:
            Dict with 'video_id' and 'url' keys

        Raises:
            UploadError: On upload failure
        """
        pass

    async def upload(
        self,
        video_path: Path,
        title: str,
        description: str,
        tags: List[str],
        thumbnail_path: Optional[Path] = None,
        **kwargs
    ) -> Dict[str, str]:
        """
        Upload video with retry logic and timeout management.

        This is the public method that should be called by pipeline steps.

        Args:
            video_path: Path to video file
            title: Video title
            description: Video description
            tags: List of tags/hashtags
            thumbnail_path: Optional thumbnail image
            **kwargs: Platform-specific options

        Returns:
            Dict with 'video_id' and 'url' keys:
            {
                'video_id': 'abc123',
                'url': 'https://platform.com/video/abc123'
            }

        Raises:
            UploadError: On final upload failure after retries
            TimeoutError: If upload exceeds timeout
        """
        logger.info(f"Starting {self.platform} upload: {video_path.name}")
        logger.debug(f"Title: {title}")
        logger.debug(f"Tags: {tags}")

        # Validate inputs
        if not video_path.exists():
            raise ValidationError(
                platform=self.platform,
                message=f"Video file not found: {video_path}"
            )

        try:
            # Upload with timeout
            result = await asyncio.wait_for(
                self._upload_with_retry(
                    video_path=video_path,
                    title=title,
                    description=description,
                    tags=tags,
                    thumbnail_path=thumbnail_path,
                    **kwargs
                ),
                timeout=self.timeout
            )

            logger.success(f"{self.platform} upload successful: {result['url']}")
            return result

        except asyncio.TimeoutError as e:
            logger.error(f"{self.platform} upload timeout ({self.timeout}s)")
            raise UploadError(
                platform=self.platform,
                reason=f"Upload timed out after {self.timeout}s",
                original=e,
                retry_able=False,
            )

        except RetryError as e:
            logger.error(f"{self.platform} upload failed after {self.max_retries} retries")
            # Extract original exception from retry error
            original = e.last_attempt.exception() if hasattr(e, 'last_attempt') else e
            raise UploadError(
                platform=self.platform,
                reason=f"Failed after {self.max_retries} retries",
                original=original,
                retry_able=False,
            )

    @retry(
        stop=stop_after_attempt(3),  # Override with self.max_retries in __init__
        wait=wait_exponential(multiplier=1, min=4, max=60),
        retry=retry_if_exception_type((
            TimeoutError,
            ConnectionError,
            RateLimitError,
        )),
        reraise=True,
    )
    async def _upload_with_retry(
        self,
        video_path: Path,
        title: str,
        description: str,
        tags: List[str],
        thumbnail_path: Optional[Path] = None,
        **kwargs
    ) -> Dict[str, str]:
        """
        Upload implementation with automatic retry on transient errors.

        This method wraps _upload_impl with tenacity retry logic.
        Only retries on transient errors (timeout, connection, rate limit).
        Immediately fails on auth/validation errors.
        """
        try:
            return await self._upload_impl(
                video_path=video_path,
                title=title,
                description=description,
                tags=tags,
                thumbnail_path=thumbnail_path,
                **kwargs
            )

        except (AuthenticationError, ValidationError):
            # Don't retry auth/validation errors
            raise

        except TimeoutError:
            logger.warning(f"{self.platform} upload timeout, retrying...")
            raise

        except ConnectionError:
            logger.warning(f"{self.platform} connection error, retrying...")
            raise

        except RateLimitError:
            logger.warning(f"{self.platform} rate limited, retrying with backoff...")
            raise

        except Exception as e:
            # Catch-all for unexpected errors
            logger.exception(f"{self.platform} upload failed unexpectedly")
            raise UploadError(
                platform=self.platform,
                reason="Unexpected error",
                original=e,
                retry_able=False,
            )

    def _validate_metadata(
        self,
        title: str,
        description: str,
        tags: List[str],
        max_title_len: int = 100,
        max_desc_len: int = 5000,
        max_tags: int = 15,
    ):
        """
        Validate metadata against platform limits.

        Args:
            title: Video title
            description: Video description
            tags: List of tags
            max_title_len: Maximum title length (platform-specific)
            max_desc_len: Maximum description length (platform-specific)
            max_tags: Maximum number of tags (platform-specific)

        Raises:
            ValidationError: If metadata exceeds platform limits
        """
        if len(title) > max_title_len:
            raise ValidationError(
                platform=self.platform,
                message=f"Title too long: {len(title)} chars (max {max_title_len})"
            )

        if len(description) > max_desc_len:
            raise ValidationError(
                platform=self.platform,
                message=f"Description too long: {len(description)} chars (max {max_desc_len})"
            )

        if len(tags) > max_tags:
            raise ValidationError(
                platform=self.platform,
                message=f"Too many tags: {len(tags)} (max {max_tags})"
            )
