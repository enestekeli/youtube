"""DTOs for clip operations"""
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional
from domain.entities import Clip, Channel, VideoQuality
from config.settings import settings


# ============================================================================
# Clip Selection DTOs
# ============================================================================

@dataclass
class SelectClipRequest:
    """Request to select a clip"""
    channels: List[Channel]
    movie_title: Optional[str] = None  # If specific movie requested
    max_videos_per_channel: int = settings.clip_channel_fetch_max_videos
    fallback_last_urls: List[str] = field(default_factory=list)
    selection_top_k: int = settings.clip_selection_top_k
    exploration_rate: float = settings.clip_selection_exploration_rate
    excluded_urls: List[str] = field(default_factory=list)
    excluded_video_ids: List[str] = field(default_factory=list)


@dataclass
class SelectClipResponse:
    """Response from clip selection"""
    clip: Clip
    source_channel: Optional[Channel] = None


# ============================================================================
# Clip Download DTOs
# ============================================================================

@dataclass
class DownloadClipRequest:
    """Request to download a clip"""
    clip: Clip
    quality: VideoQuality
    output_path: Path


@dataclass
class DownloadClipResponse:
    """Response from clip download"""
    clip: Clip  # Updated with local_path and duration
    actual_quality: VideoQuality  # May differ if fallback occurred
