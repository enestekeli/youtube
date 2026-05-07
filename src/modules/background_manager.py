"""
Manager for satisfying background footage (Minecraft Parkour, GTA 5 Ramps, etc.)
"""

import random
from pathlib import Path
from typing import List, Optional
from loguru import logger

from config.settings import settings
from infrastructure.clients.ytdlp_client import YtdlpClient

class BackgroundManager:
    """Manages downloading and selecting satisfying background footage"""
    
    DEFAULT_SOURCES = [
        "https://www.youtube.com/watch?v=n_Dv4974Q_A", # Minecraft Parkour
        "https://www.youtube.com/watch?v=intRX779llg", # GTA 5 Ramps
        "https://www.youtube.com/watch?v=7X8mX6mUf6I", # ASMR Satisfying
    ]

    def __init__(self, backgrounds_dir: Path = None):
        self.backgrounds_dir = backgrounds_dir or (Path(settings.assets_dir) / "backgrounds")
        self.backgrounds_dir.mkdir(parents=True, exist_ok=True)
        self.ytdlp = YtdlpClient()

    async def get_random_background(self) -> Path:
        """
        Returns a random background video path. 
        Downloads if no backgrounds exist.
        """
        existing = list(self.backgrounds_dir.glob("*.mp4"))
        
        if not existing:
            logger.info("No background footage found. Downloading defaults...")
            await self.ensure_backgrounds()
            existing = list(self.backgrounds_dir.glob("*.mp4"))
            
        if not existing:
            raise RuntimeError("Failed to obtain background footage")
            
        return random.choice(existing)

    async def ensure_backgrounds(self, limit: int = 2):
        """Ensures at least 'limit' backgrounds are downloaded"""
        existing = list(self.backgrounds_dir.glob("*.mp4"))
        if len(existing) >= limit:
            return

        sources = list(self.DEFAULT_SOURCES)
        random.shuffle(sources)
        
        count = 0
        for url in sources:
            if count >= limit:
                break
            
            try:
                logger.info(f"Downloading background: {url}")
                output_path = self.backgrounds_dir / f"bg_{count}_{random.randint(1000, 9999)}.mp4"
                await self.ytdlp.download_video(url, output_path=output_path)
                count += 1
            except Exception as e:
                logger.warning(f"Failed to download background {url}: {e}")

    def list_backgrounds(self) -> List[Path]:
        """List all available background videos"""
        return list(self.backgrounds_dir.glob("*.mp4"))
