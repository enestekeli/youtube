"""
Tests for ThumbnailGenerator consolidation and effects.
"""
import shutil
from pathlib import Path
from unittest.mock import MagicMock, patch

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from modules.thumbnail import ThumbnailGenerator

class TestThumbnailGenerator:
    
    def setup_method(self):
        self.generator = ThumbnailGenerator()
        self.temp_dir = Path("tests/temp_thumbnails")
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        # Mock data_dir to use temp dir
        self.generator.data_dir = self.temp_dir
        
        # Create a dummy frame for testing
        from PIL import Image
        img = Image.new('RGB', (1920, 1080), color = 'red')
        img.save(self.temp_dir / "thumbnail_frame.jpg")

    def teardown_method(self):
        if self.temp_dir.exists():
            shutil.rmtree(self.temp_dir)

    def test_find_font_returns_path_or_default(self):
        """Should find a valid font path or fallback to arial.ttf."""
        font = self.generator._find_font()
        assert isinstance(font, str)
        assert font.endswith(".ttf")

    @patch("subprocess.run")
    def test_generate_dark_mood_variant(self, mock_run):
        """Should generate dark mood style thumbnail."""
        # Mock ffmpeg success
        mock_run.return_value = MagicMock(returncode=0)
        
        # Mock _extract_frame to return our dummy image
        with patch.object(self.generator, '_extract_frame', return_value=self.temp_dir / "thumbnail_frame.jpg"):
            output = self.generator.generate(
                video_path=Path("dummy.mp4"),
                title_text="Dark Mood Hook",
                movie_title="Movie Title",
                variant="dark_mood"
            )
            
            assert output.exists()
            # Verify file created
            assert output.parent == self.temp_dir

    @patch("subprocess.run")
    def test_generate_clean_variant(self, mock_run):
        """Should generate clean style thumbnail."""
        mock_run.return_value = MagicMock(returncode=0)
        
        with patch.object(self.generator, '_extract_frame', return_value=self.temp_dir / "thumbnail_frame.jpg"):
            output = self.generator.generate(
                video_path=Path("dummy.mp4"),
                title_text="Clean Hook",
                movie_title="Movie Title",
                variant="clean"
            )
            assert output.exists()

    @patch("subprocess.run")
    def test_generate_pop_variant(self, mock_run):
        """Should generate pop style thumbnail."""
        mock_run.return_value = MagicMock(returncode=0)
        
        with patch.object(self.generator, '_extract_frame', return_value=self.temp_dir / "thumbnail_frame.jpg"):
            output = self.generator.generate(
                video_path=Path("dummy.mp4"),
                title_text="Pop Hook",
                movie_title="Movie Title",
                variant="pop"
            )
            assert output.exists()
