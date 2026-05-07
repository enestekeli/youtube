"""
Custom exceptions for YouTube Automation with granular hierarchy for RetryPolicy.
"""

class YouTubeAutomationError(Exception):
    """Base exception for all automation errors with taxonomy support"""
    def __init__(self, message: str, code: str = "GENERIC_ERROR", reason: str = "Unknown", retryable: bool = False):
        super().__init__(message)
        self.message = message
        self.code = code
        self.reason = reason
        self.retryable = retryable

    def __str__(self):
        return f"[{self.code}] {self.message} (Reason: {self.reason}, Retryable: {self.retryable})"

# --- Permanent Errors (Fail Fast) ---
class PermanentError(YouTubeAutomationError):
    """Errors that will not resolve with a retry (e.g. config missing, billing)"""
    def __init__(self, message: str, code: str = "PERMANENT_ERROR", reason: str = "Permanent failure"):
        super().__init__(message, code=code, reason=reason, retryable=False)

class ConfigurationError(PermanentError):
    def __init__(self, message: str):
        super().__init__(message, code="CONFIG_ERROR", reason="Invalid or missing configuration")

class QuotaExceededError(PermanentError):
    def __init__(self, message: str):
        super().__init__(message, code="QUOTA_EXCEEDED", reason="API limit or balance reached")

class ResourceError(PermanentError):
    def __init__(self, message: str):
        super().__init__(message, code="RESOURCE_MISSING", reason="Critical file or tool missing")


# --- Transient Errors (Retry with Backoff) ---
class TransientError(YouTubeAutomationError):
    """Errors that might resolve with a retry (e.g. network glitch, timeout)"""
    def __init__(self, message: str, code: str = "TRANSIENT_ERROR", reason: str = "Temporary failure"):
        super().__init__(message, code=code, reason=reason, retryable=True)

class NetworkError(TransientError):
    def __init__(self, message: str):
        super().__init__(message, code="NETWORK_ERROR", reason="Connection timeout or DNS failure")

class ServiceUnavailableError(TransientError):
    def __init__(self, message: str):
        super().__init__(message, code="SERVICE_UNAVAILABLE", reason="External service is down (503/504)")


# --- Content Quality Errors (Retry with NEW Content) ---
class ContentError(YouTubeAutomationError):
    """Base for content generation failures"""
    def __init__(self, message: str, code: str = "CONTENT_ERROR", reason: str = "Inconsistent content", retryable: bool = True):
        super().__init__(message, code=code, reason=reason, retryable=retryable)

class ContentQualityError(ContentError):
    """Raised when context fails quality checks. Retry Strategy: Try again with a DIFFERENT clip."""
    def __init__(self, message: str, code: str = "QUALITY_ERROR", reason: str = "Output does not meet quality standards"):
        super().__init__(message, code=code, reason=reason, retryable=True)

class DuplicateContentError(ContentQualityError):
    def __init__(self, message: str):
        super().__init__(message, code="DUPLICATE_CONTENT", reason="Content already exists in history")

class LowQualityVideoError(ContentQualityError):
    def __init__(self, message: str):
        super().__init__(message, code="LOW_QUALITY_VIDEO", reason="No clean segments or bad OCR result")


# --- Legacy/Generic ---
class PipelineError(YouTubeAutomationError):
    def __init__(self, message: str):
        super().__init__(message, code="PIPELINE_ERROR", reason="Uncaught step failure", retryable=False)

class MediaProcessingError(YouTubeAutomationError):
    def __init__(self, message: str):
        super().__init__(message, code="MEDIA_ERROR", reason="FFmpeg or image processing failed", retryable=False)
