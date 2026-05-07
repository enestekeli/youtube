import sys
import os
import asyncio
sys.path.append(os.getcwd())
sys.path.append(os.path.join(os.getcwd(), 'src'))

from loguru import logger
from config.settings import settings
from modules.audio import AudioPipeline

async def test_audio_whitelist():
    # Force strict whitelist mode for testing
    settings.music_selection_mode = "strict_whitelist"
    settings.audio_find_music_max_results = 2
    
    pipeline = AudioPipeline()
    
    print("\n--- Testing Strict Whitelist Mode ---")
    try:
        # Test 1: Known genre with whitelist (Action)
        vid_id = await pipeline.find_music("action music", genre_name="action")
        print(f"✅ Action Music found (Whitelist): {vid_id}")
        
        # Test 2: Known genre with whitelist (Drama)
        vid_id = await pipeline.find_music("drama music", genre_name="drama")
        print(f"✅ Drama Music found (Whitelist): {vid_id}")
        
    except Exception as e:
        print(f"❌ Strict Whitelist Test Failed: {e}")

    # Test 3: Unknown genre (should fallback to generic whitelist or fail)
    print("\n--- Testing Unknown Genre Fallback ---")
    try:
        vid_id = await pipeline.find_music("weird genre music", genre_name="weird_genre")
        print(f"✅ Unknown Genre fallback found: {vid_id}")
    except RuntimeError as e:
        print(f"✅ Correctly raised error for unknown genre in strict mode (if that was expected behavior): {e}")
    except Exception as e:
        print(f"❌ Unexpected error: {e}")

    # Test 4: Auto Mode
    print("\n--- Testing Auto Mode (Search Fallback) ---")
    settings.music_selection_mode = "auto"
    try:
        # Use a query that definitely isn't in whitelist but valid on YouTube
        vid_id = await pipeline.find_music("lofi hip hop", genre_name="lofi")
        print(f"✅ Auto Mode found music: {vid_id}")
    except Exception as e:
        print(f"❌ Auto Mode Failed: {e}")

if __name__ == "__main__":
    asyncio.run(test_audio_whitelist())
