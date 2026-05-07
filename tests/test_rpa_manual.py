import asyncio
import os
from pathlib import Path
import sys

# Add src to path
sys.path.append(str(Path(__file__).parent.parent))

from src.modules.upload.instagram_rpa_uploader import InstagramRPAUploader
from src.modules.upload.tiktok_rpa_uploader import TikTokRPAUploader
from src.modules.upload.facebook_rpa_uploader import FacebookRPAUploader
from loguru import logger

# Test assets
TEST_VIDEO = Path("outputs/test_video.mp4")
TEST_CAPTION = "RPA Test Upload 🚀 #automation #test"
TEST_TAGS = ["test", "rpa"]

async def create_dummy_video():
    """Create a dummy video if it doesn't exist for testing."""
    if not TEST_VIDEO.exists():
        logger.info("Creating dummy test video...")
        TEST_VIDEO.parent.mkdir(exist_ok=True)
        # We need a valid video file. 
        # Since we can't easily generate one without ffmpeg/opencv dependency issues, 
        # we will ask user to ensure a video exists or copy one.
        # For now, let's check if there is ANY mp4 in outputs to use
        mp4s = list(Path("outputs").glob("*.mp4"))
        if mp4s:
            logger.info(f"Using existing video for test: {mp4s[0]}")
            return mp4s[0]
        else:
            logger.error(f"Please place a valid video file at {TEST_VIDEO} for testing.")
            return None
    return TEST_VIDEO

async def test_instagram():
    logger.info("--- Testing Instagram RPA ---")
    uploader = InstagramRPAUploader(headless=False) # Visible for debugging
    video = await create_dummy_video()
    if not video: return
    
    # Check login first
    if not uploader.cookie_file.exists():
        logger.warning("No cookies found. Please run 'python main.py instagram-login' first.")
        return

    try:
        result = await uploader.upload(video, TEST_CAPTION, TEST_TAGS)
        logger.info(f"Instagram Result: {result}")
    except Exception as e:
        logger.error(f"Instagram Failed: {e}")

async def test_tiktok():
    logger.info("--- Testing TikTok RPA ---")
    uploader = TikTokRPAUploader(headless=False)
    video = await create_dummy_video()
    if not video: return

    if not uploader.user_data_dir.exists():
        logger.warning("No profile found. Please run 'python main.py tiktok-login' first.")
        return

    try:
        result = await uploader.upload(video, TEST_CAPTION, TEST_TAGS)
        logger.info(f"TikTok Result: {result}")
    except Exception as e:
        logger.error(f"TikTok Failed: {e}")

async def test_facebook():
    logger.info("--- Testing Facebook RPA ---")
    uploader = FacebookRPAUploader(headless=False)
    video = await create_dummy_video()
    if not video: return

    if not uploader.cookie_file.exists():
        logger.warning("No cookies found. Please run 'python main.py facebook-login' first.")
        return

    try:
        result = await uploader.upload(video, TEST_CAPTION, TEST_TAGS)
        logger.info(f"Facebook Result: {result}")
    except Exception as e:
        logger.error(f"Facebook Failed: {e}")

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--platform", choices=["instagram", "tiktok", "facebook"], required=True)
    args = parser.parse_args()

    if args.platform == "instagram":
        asyncio.run(test_instagram())
    elif args.platform == "tiktok":
        asyncio.run(test_tiktok())
    elif args.platform == "facebook":
        asyncio.run(test_facebook())
