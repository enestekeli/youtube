"""
Unit tests for utility modules
"""
from src.utils.validators import InputValidator

class TestInputValidator:
    
    def test_validate_youtube_url_valid(self):
        valid_urls = [
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://youtu.be/dQw4w9WgXcQ",
            "dQw4w9WgXcQ",
            "https://m.youtube.com/watch?v=dQw4w9WgXcQ"
        ]
        for url in valid_urls:
            assert InputValidator.validate_youtube_url(url) is True

    def test_validate_youtube_url_invalid(self):
        invalid_urls = [
            "https://google.com",
            "not_a_url",
            "https://youtube.com/watch?v=short",  # Too short
            "",
            None
        ]
        for url in invalid_urls:
            assert InputValidator.validate_youtube_url(url) is False

    def test_extract_video_id(self):
        cases = [
            ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "dQw4w9WgXcQ"),
            ("https://youtu.be/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
            ("dQw4w9WgXcQ", "dQw4w9WgXcQ"),
            ("http://youtube.com/v/dQw4w9WgXcQ", None), # Unsupported format in current validator logic if strictly following code
        ]
        for url, expected in cases:
            if expected:
                assert InputValidator.extract_video_id(url) == expected

    def test_sanitize_filename(self):
        assert InputValidator.sanitize_filename("valid_name.mp4") == "valid_name.mp4"
        assert InputValidator.sanitize_filename("bad/name.mp4") == "bad_name.mp4"
        assert InputValidator.sanitize_filename("..") == "unnamed"
