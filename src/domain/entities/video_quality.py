"""Video quality value object"""
from dataclasses import dataclass


@dataclass(frozen=True)
class VideoQuality:
    """
    Video quality specification (immutable)

    Represents target video quality with fallback chain
    """
    height: int  # e.g., 1080, 720, 480
    format: str = "mp4"  # Output format

    def __post_init__(self):
        """Validate quality settings"""
        if self.height <= 0:
            raise ValueError(f"Height must be positive: {self.height}")
        valid_formats = ["mp4", "webm", "mkv"]
        if self.format not in valid_formats:
            raise ValueError(f"Invalid format: {self.format}. Must be one of {valid_formats}")

    @property
    def quality_string(self) -> str:
        """Get quality as string (e.g., '1080p')"""
        return f"{self.height}p"

    def lower_quality(self) -> "VideoQuality":
        """
        Get lower quality for fallback

        Returns:
            New VideoQuality with lower resolution

        Raises:
            ValueError: If already at lowest quality
        """
        fallback_chain = [2160, 1440, 1080, 720, 480]

        try:
            current_index = fallback_chain.index(self.height)
            if current_index >= len(fallback_chain) - 1:
                raise ValueError(f"Already at lowest quality: {self.height}p")
            next_height = fallback_chain[current_index + 1]
            return VideoQuality(height=next_height, format=self.format)
        except ValueError:
            # Current height not in chain, find next lower
            lower = [h for h in fallback_chain if h < self.height]
            if not lower:
                raise ValueError(f"No lower quality available for {self.height}p")
            return VideoQuality(height=lower[0], format=self.format)

    @classmethod
    def from_string(cls, quality_str: str, format: str = "mp4") -> "VideoQuality":
        """
        Create VideoQuality from string like '1080p'

        Args:
            quality_str: Quality string (e.g., '1080p', '720p', 'best')
            format: Output format

        Returns:
            VideoQuality instance
        """
        if quality_str == "best":
            return cls(height=1080, format=format)

        # Extract numeric part
        height_str = quality_str.rstrip("p").rstrip("P")
        try:
            height = int(height_str)
            return cls(height=height, format=format)
        except ValueError:
            raise ValueError(f"Invalid quality string: {quality_str}")

    def __str__(self) -> str:
        return f"{self.height}p {self.format}"
