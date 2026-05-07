"""
Input validation utilities for security and data integrity
"""

import re
from urllib.parse import urlparse
from typing import Optional
from loguru import logger


class InputValidator:
    """Centralized input validation for user inputs"""
    
    # Allowed YouTube domains
    YOUTUBE_DOMAINS = {"youtube.com", "youtu.be", "www.youtube.com", "m.youtube.com"}
    
    # YouTube video ID pattern (11 characters: alphanumeric, dash, underscore)
    VIDEO_ID_PATTERN = re.compile(r'^[A-Za-z0-9_-]{11}$')
    
    @classmethod
    def validate_youtube_url(cls, url: str) -> bool:
        """
        Validate YouTube URL format and domain
        
        Args:
            url: YouTube URL or video ID to validate
            
        Returns:
            True if valid, False otherwise
            
        Examples:
            >>> InputValidator.validate_youtube_url("https://youtube.com/watch?v=dQw4w9WgXcQ")
            True
            >>> InputValidator.validate_youtube_url("dQw4w9WgXcQ")
            True
            >>> InputValidator.validate_youtube_url("https://malicious.com/watch?v=test")
            False
        """
        if not url or not isinstance(url, str):
            logger.warning("Invalid URL: empty or non-string")
            return False
        
        url = url.strip()
        
        # Check if it's a direct video ID (11 characters)
        if cls.VIDEO_ID_PATTERN.match(url):
            return True
        
        # Validate full URL
        try:
            parsed = urlparse(url)
            
            # Check scheme
            if parsed.scheme not in {"http", "https"}:
                logger.warning(f"Invalid URL scheme: {parsed.scheme}")
                return False
            
            # Check domain
            domain = parsed.netloc.lower()
            if domain and domain not in cls.YOUTUBE_DOMAINS:
                logger.warning(f"Invalid domain: {domain} (not in allowed YouTube domains)")
                return False
            if not domain:
                 return False
            
            # For youtube.com, check for video ID in query params
            if "youtube.com" in domain:
                if not parsed.query or "v=" not in parsed.query:
                    logger.warning("Missing video ID in YouTube URL")
                    return False
                
                # Verify video ID format
                from urllib.parse import parse_qs
                qs = parse_qs(parsed.query)
                if "v" not in qs or not cls.VIDEO_ID_PATTERN.match(qs["v"][0]):
                    logger.warning("Invalid video ID format in URL")
                    return False
            
            return True
            
        except Exception as e:
            logger.error(f"URL validation error: {e}")
            return False
    
    @classmethod
    def extract_video_id(cls, url: str) -> Optional[str]:
        """
        Extract valid YouTube video ID from URL or return None
        
        Args:
            url: YouTube URL or video ID
            
        Returns:
            11-character video ID or None if invalid
        """
        if not url:
            return None
        
        url = url.strip()
        
        # Direct video ID
        if cls.VIDEO_ID_PATTERN.match(url):
            return url
        
        # Extract from URL
        try:
            parsed = urlparse(url)
            
            # youtube.com/watch?v=VIDEO_ID
            if "youtube.com" in parsed.netloc:
                from urllib.parse import parse_qs
                params = parse_qs(parsed.query)
                if "v" in params and params["v"]:
                    video_id = params["v"][0]
                    if cls.VIDEO_ID_PATTERN.match(video_id):
                        return video_id
            
            # youtu.be/VIDEO_ID
            elif "youtu.be" in parsed.netloc:
                video_id = parsed.path.lstrip('/')
                if cls.VIDEO_ID_PATTERN.match(video_id):
                    return video_id
            
        except Exception as e:
            logger.error(f"Video ID extraction error: {e}")
        
        return None
    
    @classmethod
    def sanitize_filename(cls, filename: str, max_length: int = 200) -> str:
        """
        Sanitize filename to prevent path traversal and filesystem issues
        
        Args:
            filename: Input filename
            max_length: Maximum allowed length
            
        Returns:
            Sanitized filename safe for filesystem
        """
        if not filename:
            return "unnamed"
        
        # Remove path separators and dangerous characters
        dangerous_chars = ['/', '\\', '..', '<', '>', ':', '"', '|', '?', '*', '\0']
        sanitized = filename
        
        for char in dangerous_chars:
            sanitized = sanitized.replace(char, '_')
        
        # Remove leading/trailing dots and spaces
        sanitized = sanitized.strip('. ')
        
        # Truncate to max length
        if len(sanitized) > max_length:
            sanitized = sanitized[:max_length]
        
        # Fallback if empty after sanitization or just underscores
        if not sanitized or all(c == '_' for c in sanitized):
            return "unnamed"
        
        return sanitized
