"""
Calendar Manager Module
Manages scheduled movie topics for specific dates.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict
from loguru import logger
from config.settings import settings


class CalendarManager:
    """
    Simple JSON-based calendar for scheduling specific movies on specific dates.
    File format:
    {
        "YYYY-MM-DD": "Movie Title",
        "2024-05-20": "The Matrix"
    }
    """

    def __init__(self, calendar_path: Optional[Path] = None):
        self.calendar_path = calendar_path or (settings.data_dir / "calendar.json")
        self._ensure_calendar_exists()

    def _ensure_calendar_exists(self):
        if not self.calendar_path.exists():
            with open(self.calendar_path, "w", encoding="utf-8") as f:
                json.dump({}, f)

    def get_scheduled_movie(self, date_str: Optional[str] = None) -> Optional[str]:
        """
        Get the movie scheduled for the given date (default: today).
        """
        if not date_str:
            date_str = datetime.now().strftime("%Y-%m-%d")

        try:
            with open(self.calendar_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            
            movie = data.get(date_str)
            if movie:
                logger.info(f"Calendar: Found scheduled movie for {date_str}: {movie}")
                return movie
            
            return None
        except Exception as e:
            logger.error(f"Calendar: Failed to read calendar: {e}")
            return None

    def schedule_movie(self, date_str: str, movie_title: str):
        """
        Schedule a movie for a specific date (YYYY-MM-DD).
        """
        try:
            with open(self.calendar_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            
            data[date_str] = movie_title
            
            with open(self.calendar_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4)
            
            logger.success(f"Calendar: Scheduled '{movie_title}' for {date_str}")
        except Exception as e:
            logger.error(f"Calendar: Failed to update calendar: {e}")
