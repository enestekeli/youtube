"""External service clients"""
from .ytdlp_client import (
    YtdlpClient,
    YtdlpError,
    VideoUnavailableError,
    QualityNotAvailableError,
    NetworkTimeoutError,
    AgeRestrictedError,
    FormatNotAvailableError,
)

__all__ = [
    "YtdlpClient",
    "YtdlpError",
    "VideoUnavailableError",
    "QualityNotAvailableError",
    "NetworkTimeoutError",
    "AgeRestrictedError",
    "FormatNotAvailableError",
]
