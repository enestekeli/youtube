"""
Logging configuration using Loguru
"""

import sys
from loguru import logger

from config.settings import settings


def setup_logger():
    """Configure loguru logger"""

    def _ascii_safe(value: str) -> str:
        if value is None:
            return ""
        if not isinstance(value, str):
            value = str(value)
        return value.encode("ascii", errors="replace").decode("ascii")

    def _patch(record):
        # Force message and common fields to ASCII to avoid Windows console encoding errors
        record["message"] = _ascii_safe(record.get("message", ""))
        record["name"] = _ascii_safe(record.get("name", ""))
        record["function"] = _ascii_safe(record.get("function", ""))
        return record
    
    # Remove default handler
    logger.remove()
    logger.configure(patcher=_patch)
    
    # Console handler with colors
    logger.add(
        sys.stdout,
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>",
        level=settings.log_level,
        colorize=True,
    )
    
    # File handler for all logs
    log_file = settings.log_dir / "automation.log"
    logger.add(
        log_file,
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{function}:{line} - {message}",
        level="DEBUG",
        rotation="10 MB",
        retention="30 days",
        compression="zip",
    )
    
    # Error file handler
    error_file = settings.log_dir / "errors.log"
    logger.add(
        error_file,
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{function}:{line} - {message}",
        level="ERROR",
        rotation="10 MB",
        retention="90 days",
        compression="zip",
    )
    
    return logger


# Initialize logger
setup_logger()
