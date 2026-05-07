"""
Vertical Split-Screen Video Editor
Composes movie clips on top and satisfying footage on bottom.
"""

from pathlib import Path
from typing import List, Optional
from loguru import logger

from config.settings import settings
from utils.ffmpeg_wrapper import run_ffmpeg, get_video_duration

class SplitScreenEditor:
    """Handles vertical split-screen composition using FFmpeg"""

    def __init__(self, width: int = 1080, height: int = 1920):
        self.width = width
        self.height = height

    def create_split_screen(
        self,
        movie_path: Path,
        background_path: Path,
        output_path: Path,
        movie_height_ratio: float = 0.5,
        add_progress_bar: bool = True,
    ) -> Path:
        """
        Creates a vertical split-screen video.
        
        Args:
            movie_path: Path to the main movie clip
            background_path: Path to the satisfying background
            output_path: Final output path
            movie_height_ratio: Ratio of the total height for the movie part (default 0.5)
            add_progress_bar: Whether to add a dynamic progress bar at the bottom
        """
        logger.info(f"Creating split-screen video: {movie_path.name} + {background_path.name}")
        
        movie_h = int(self.height * movie_height_ratio)
        bg_h = self.height - movie_h
        
        movie_dur = get_video_duration(movie_path)
        
        # FFmpeg filter_complex breakdown:
        # [0:v] - Main movie clip
        # [1:v] - Background clip
        # 1. Scale/Crop movie to TOP half (preserve aspect ratio, crop center)
        # 2. Scale/Crop background to BOTTOM half (loop background if needed)
        # 3. Vstack them
        # 4. Optional: Add progress bar
        
        # Use stream_loop -1 for background to ensure it covers movie duration
        # We use -shortest on the output to match movie duration
        
        filter_parts = [
            # Prepare Top (Movie)
            f"[0:v]scale=-2:{movie_h}:flags=lanczos,crop={self.width}:{movie_h}:(iw-{self.width})/2:0,setsar=1[top];",
            # Prepare Bottom (Background)
            f"[1:v]scale=-2:{bg_h}:flags=lanczos,crop={self.width}:{bg_h}:(iw-{self.width})/2:0,setsar=1[bottom];",
            # Vertical stack
            "[top][bottom]vstack=inputs=2[stacked]"
        ]
        
        final_label = "[stacked]"
        
        if add_progress_bar:
            # Progress bar: a thin box at the bottom that grows from left to right
            # height: 10px, color: white/accent
            bar_color = getattr(settings, "progress_bar_color", "white")
            bar_h = 10
            # x = 0, y = self.height - bar_h
            # w = iw * (t/dur)
            filter_parts.append(
                f";{final_label}drawbox=x=0:y=ih-{bar_h}:w=iw*(t/{movie_dur}):h={bar_h}:color={bar_color}@0.8:t=fill[withbar]"
            )
            final_label = "[withbar]"

        filter_complex = "".join(filter_parts)
        
        args = [
            "-i", str(movie_path),
            "-stream_loop", "-1",
            "-i", str(background_path),
            "-filter_complex", filter_complex,
            "-map", final_label,
            "-map", "0:a",      # Keep movie audio
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "23",
            "-c:a", "aac",
            "-shortest",        # End when movie ends
            str(output_path)
        ]
        
        run_ffmpeg(args)
        return output_path
