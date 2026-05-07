"""
Pytest configuration and fixtures
"""
import pytest
from pathlib import Path
import sys

# Add src to python path for testing
src_path = Path(__file__).parent.parent / "src"
sys.path.append(str(src_path))
root_path = Path(__file__).parent.parent
sys.path.append(str(root_path))

@pytest.fixture
def temp_dir(tmp_path):
    """Provide a temporary directory for file operations"""
    return tmp_path

@pytest.fixture
def mock_video_file(temp_dir):
    """Create a dummy video file"""
    p = temp_dir / "test.mp4"
    p.write_text("dummy content")
    return p
