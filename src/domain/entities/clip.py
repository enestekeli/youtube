"""Clip entity - Immutable value object representing a video clip"""
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class Clip:
    """
    Film clip domain entity (immutable)

    Represents a single video clip with its metadata
    """
    url: str
    title: str
    movie_title: str
    channel: str
    video_id: str = ""
    view_count: int = 0
    duration: float = 0.0
    local_path: Optional[Path] = None

    def __post_init__(self):
        """Validate clip data"""
        if not self.url.startswith(("http://", "https://")):
            raise ValueError(f"Invalid URL: {self.url}")
        if self.duration < 0:
            raise ValueError(f"Duration cannot be negative: {self.duration}")

    def is_downloaded(self) -> bool:
        """Check if clip is downloaded locally"""
        return self.local_path is not None and self.local_path.exists()

    def with_local_path(self, path: Path) -> "Clip":
        """Return new Clip with updated local_path (immutable pattern)"""
        return Clip(
            url=self.url,
            title=self.title,
            movie_title=self.movie_title,
            channel=self.channel,
            video_id=self.video_id,
            view_count=self.view_count,
            duration=self.duration,
            local_path=path
        )

    def with_duration(self, duration: float) -> "Clip":
        """Return new Clip with updated duration"""
        return Clip(
            url=self.url,
            title=self.title,
            movie_title=self.movie_title,
            channel=self.channel,
            video_id=self.video_id,
            view_count=self.view_count,
            duration=duration,
            local_path=self.local_path
        )

    @classmethod
    def from_dict(cls, data: dict) -> "Clip":
        """Create Clip from dictionary"""
        return cls(
            url=data.get("url", ""),
            title=data.get("title", ""),
            movie_title=data.get("movie_title", data.get("title", "")),
            channel=data.get("channel", ""),
            video_id=data.get("id", data.get("video_id", "")),
            view_count=data.get("view_count", 0),
            duration=data.get("duration", 0.0),
            local_path=Path(data["local_path"]) if data.get("local_path") else None
        )

    def to_dict(self) -> dict:
        """Convert Clip to dictionary"""
        return {
            "url": self.url,
            "title": self.title,
            "movie_title": self.movie_title,
            "channel": self.channel,
            "id": self.video_id,
            "view_count": self.view_count,
            "duration": self.duration,
            "local_path": str(self.local_path) if self.local_path else None
        }
