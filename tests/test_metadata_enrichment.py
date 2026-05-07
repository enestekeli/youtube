
import asyncio
import sys
from pathlib import Path
from loguru import logger

# Add src to path
project_root = Path(__file__).resolve().parent.parent
sys.path.append(str(project_root / "src"))
sys.path.append(str(project_root)) # Add root for config

from modules.trends import TrendManager
from policies.clip_selection_policy import ClipSelectionPolicy
from modules.video import VideoPipeline
from utils.failure_tracker import FailureTracker
from config.settings import settings

async def test_metadata_flow():
    logger.info("🧪 Starting Metadata Enrichment Test...")

    # 1. Test TrendManager Enrichment
    logger.info("\n--- Testing TrendManager Enrichment ---")
    tm = TrendManager()
    
    # Force IMDb provider to test enrichment logic (mocking might be better but real API is okay for now)
    # Actually, let's use 'tmdb' for speed as it returns rich objects naturally
    # But to test the 'IMDb enrichment', we should theoretically use 'imdb'. 
    # Let's try 'tmdb' first to ensure basic rich object flow.
    trends = await tm.get_current_trends(provider="tmdb", limit=3)
    
    if not trends:
        logger.error("❌ No trends found from TMDB. user might be offline?")
        return

    first_trend = trends[0]
    logger.info(f"First Trend: {first_trend}")
    
    if not isinstance(first_trend, dict) or "tmdb_id" not in first_trend or "release_date" not in first_trend:
        logger.error("❌ Trend object is missing keys! Expected dict with tmdb_id/release_date.")
    else:
        logger.success("✅ TrendManager returned rich object.")

    # 2. Test ClipSelectionPolicy "New Release" logic
    logger.info("\n--- Testing ClipSelectionPolicy Logic ---")
    tracker = FailureTracker()
    policy = ClipSelectionPolicy(tracker)
    
    # Test date logic (Current date: 2026-02-19 from env)
    # 2026-02-15 is ~4 days ago -> NEW
    assert policy._is_new_release("2026-02-15") == True, "Recent date (2026) should be new"
    # 2020 is definitely OLD
    assert policy._is_new_release("2020-01-01") == False, "Old date should NOT be new"
    logger.success("✅ _is_new_release logic verified.")

    # 3. Test VideoPipeline Trailer Fetching (Mocked/Dry Run)
    # We won't actually download, just check if find_clean_clip accepts the ID
    logger.info("\n--- Testing VideoPipeline ID Acceptance ---")
    vp = VideoPipeline()
    
    # We will try to find a trailer for a known movie ID (e.g. Inception: 27205)
    # But we don't want to actually download. 
    # Just checking if the method signature and basic logic holds without crashing.
    try:
        # Mocking tmdb.get_trailer_url to avoid network call or relying on Inception trailer existence
        # But we want to integration test. Let's try a real ID if we can.
        # Trends ID from above.
        test_id = first_trend.get("tmdb_id")
        test_title = first_trend.get("title")
        
        logger.info(f"Attempting to find trailer for '{test_title}' (ID: {test_id})")
        # Start a dummy call - we expect it to return a URL if it works
        # This might fail if network is down or quota, but code path is what matters.
        
        # We need to mock YtdlpClient to prevent actual search or download if it proceeds to fallback
        # But we specifically want to test the `allow_trailer=True, tmdb_id=...` path.
        
        url = await vp.find_clean_clip(test_title, allow_trailer=True, tmdb_id=test_id)
        if url:
             logger.success(f"✅ VideoPipeline returned URL: {url}")
        else:
             logger.warning("⚠️ VideoPipeline returned None (maybe no trailer found, but code ran)")

    except Exception as e:
        logger.error(f"❌ VideoPipeline crashed: {e}")

    logger.success("\n🎉 Metadata Enrichment Test Suite Completed!")

if __name__ == "__main__":
    asyncio.run(test_metadata_flow())
