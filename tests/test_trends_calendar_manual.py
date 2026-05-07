
import sys
import os
from pathlib import Path
import asyncio

# Add root and src to path
root_dir = Path(__file__).resolve().parents[1]
sys.path.append(str(root_dir))
sys.path.append(str(root_dir / "src"))

from modules.trends import TrendManager
from modules.calendar_manager import CalendarManager
from config.settings import settings

async def test_trends():
    print("\n--- Testing Trend Manager ---")
    tm = TrendManager()
    
    print("Fetching IMDb Trends (Weekly Top 10)...")
    imdb_trends = await tm.get_current_trends(provider="imdb", limit=5)
    print(f"IMDb Trends: {imdb_trends}")
    
    print("\nFetching TMDB Trends (Day)...")
    tmdb_trends = await tm.get_current_trends(provider="tmdb", limit=5)
    print(f"TMDB Trends: {tmdb_trends}")

def test_calendar():
    print("\n--- Testing Calendar Manager ---")
    # Use a temp file for testing
    temp_cal = Path("temp_calendar.json")
    if temp_cal.exists():
        temp_cal.unlink()
    
    cm = CalendarManager(calendar_path=temp_cal)
    
    today = "2024-01-01" # Mock date
    movie = "The Matrix Test"
    
    print(f"Scheduling '{movie}' for {today}...")
    cm.schedule_movie(today, movie)
    
    fetched = cm.get_scheduled_movie(today)
    print(f"Fetched for {today}: {fetched}")
    
    assert fetched == movie, "Calendar fetch failed!"
    print("Calendar test PASSED")
    
    if temp_cal.exists():
        temp_cal.unlink()

if __name__ == "__main__":
    test_calendar()
    asyncio.run(test_trends())
