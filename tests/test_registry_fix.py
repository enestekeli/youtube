
import sys
from pathlib import Path

# Add root and src to path
root_dir = Path(__file__).resolve().parents[1]
sys.path.append(str(root_dir))
sys.path.append(str(root_dir / "src"))

from database.registry import VideoRegistry

def test_registry_fix():
    print("Testing VideoRegistry.is_title_processed...")
    registry = VideoRegistry()
    
    # Check if method exists
    if hasattr(registry, "is_title_processed"):
        print("SUCCESS: Method 'is_title_processed' found.")
        
        # Determine a title that (likely) hasn't been processed
        test_title = "NonExistentMovie12345"
        result = registry.is_title_processed(test_title)
        print(f"Result for '{test_title}': {result}")
        assert result is False
        
        print("Registry fix verification PASSED.")
    else:
        print("FAILURE: Method 'is_title_processed' NOT found.")
        exit(1)

if __name__ == "__main__":
    test_registry_fix()
