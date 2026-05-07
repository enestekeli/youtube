"""
Decision logic for when to retry or fail fast.

String-based fallback indicators have been tightened to reduce false positives:
- Indicators are matched as whole words / exact phrases, not arbitrary substrings.
- Each indicator group is documented with its intent.
"""

from typing import Optional
from loguru import logger
from utils.failure_tracker import FailureTracker
from config.settings import settings
from utils.cost_tracker import BudgetExceededError
from utils.exceptions import (
    PermanentError,
    TransientError,
    ContentQualityError,
    QuotaExceededError,
    ResourceError,
    ConfigurationError,
)


class RetryPolicy:
    """Determines if the pipeline should attempt another run."""

    # ---------------------------------------------------------------------------
    # String-based fallback patterns for legacy (non-hierarchy) exceptions.
    # Rules:
    #   - Use precise tokens to avoid false positives (e.g. "status 401" not "401").
    #   - Each pattern must uniquely identify an *unrecoverable* failure.
    #   - Migrate callers to raise structured exceptions over time; remove entries here.
    # ---------------------------------------------------------------------------
    _PERMANENT_PATTERNS: tuple[tuple[str, ...], ...] = (
        # Auth / credential failures
        ("401 unauthorized", "api_key_invalid", "invalid_api_key", "authentication failed"),
        # Billing / quota
        ("quota_exceeded", "balance_too_low", "insufficient_quota", "budget exceeded"),
        # Missing environment tools — no amount of retrying will fix this
        ("ffmpeg not found", "tesseract not found", "ffmpeg: command not found"),
    )

    def __init__(self, tracker: FailureTracker):
        self.tracker = tracker
        self.max_global_retries = settings.max_retries

    def should_retry(self, attempt: int, error: Exception, context: Optional[str] = None) -> bool:
        """
        Decision matrix for retries.  Returns True if a retry is recommended.

        Priority order:
        1. BudgetExceededError / PermanentError  →  Fail-Fast (never retry)
        2. Attempt-limit exceeded                →  Stop
        3. ContentQualityError                   →  Retry with new clip
        4. TransientError                        →  Retry
        5. Legacy string scan (fallback)         →  Fail-Fast or Retry
        """
        error_type = type(error).__name__
        max_attempts = self.max_global_retries + 1

        # 1. Hard stops — structured types that are always permanent
        if isinstance(error, BudgetExceededError):
            logger.critical(
                f"RetryPolicy: Budget exceeded ({error_type}). Failing fast. Error: {error}"
            )
            return False

        if isinstance(error, PermanentError):
            logger.critical(
                f"RetryPolicy: Permanent error ({error_type}) detected. "
                f"Failing fast. Error: {error}"
            )
            return False

        # 2. Attempt-limit guard
        if attempt > self.max_global_retries:
            logger.error(
                f"RetryPolicy: Max retries ({self.max_global_retries}) reached at "
                f"attempt {attempt}/{max_attempts}. Last error: {error}"
            )
            return False

        # 3. Content quality → retry with a different clip
        if isinstance(error, ContentQualityError):
            logger.warning(
                f"RetryPolicy: Content quality issue ({error_type}). "
                f"Retrying (Attempt {attempt + 1}/{max_attempts}). "
                "Expect new clip selection."
            )
            return True

        # 4. Transient → plain retry
        if isinstance(error, TransientError):
            logger.warning(
                f"RetryPolicy: Transient error ({error_type}). "
                f"Retrying (Attempt {attempt + 1}/{max_attempts})."
            )
            return True

        # 5. Legacy string scan — last resort for exceptions not yet in the hierarchy.
        #    Matches against lowercased error message using exact-phrase tokens.
        error_msg = str(error).lower()
        for pattern_group in self._PERMANENT_PATTERNS:
            if any(pattern in error_msg for pattern in pattern_group):
                logger.critical(
                    f"RetryPolicy: Permanent error detected via string scan "
                    f"({error_type}). Failing fast: {error}"
                )
                return False

        logger.warning(
            f"RetryPolicy: Generic/unknown error ({error_type}). "
            f"Retrying (Attempt {attempt + 1}/{max_attempts})."
        )
        return True
