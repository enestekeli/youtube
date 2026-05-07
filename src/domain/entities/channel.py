"""Channel entity"""
from dataclasses import dataclass
from typing import List


@dataclass(frozen=True)
class Channel:
    """
    YouTube channel entity (immutable)

    Represents a content source channel with metadata
    """
    url: str
    name: str = ""
    weight: float = 1.0  # Selection weight (higher = more likely)
    keywords: List[str] = None  # Search keywords for this channel

    def __post_init__(self):
        """Validate channel data"""
        if not self.url:
            raise ValueError("Channel URL cannot be empty")
        if self.weight <= 0:
            raise ValueError(f"Weight must be positive: {self.weight}")

        # Handle mutable default
        if self.keywords is None:
            object.__setattr__(self, 'keywords', [])

    @classmethod
    def from_url(cls, url: str, weight: float = 1.0) -> "Channel":
        """Create Channel from URL with default weight"""
        # Extract channel name from URL
        name = url.split("/")[-1].lstrip("@")
        return cls(url=url, name=name, weight=weight)

    def __str__(self) -> str:
        return f"Channel({self.name or self.url}, weight={self.weight})"
