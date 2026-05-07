"""
Platform-specific render profiles for social media uploads.

Each profile defines the encoding constraints for a target platform.
``prepare_for_platform()`` transcodes the source video only when needed
and returns a platform-ready Path.  The caller is responsible for
cleaning up any temporary file returned (``is_temp=True``).
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from loguru import logger


@dataclass(frozen=True)
class PlatformProfile:
    """Encoding requirements for a social media platform."""

    name: str

    # Video
    max_bitrate_kbps: Optional[int] = None   # None = no limit
    video_fps: Optional[int] = None          # None = keep source fps
    max_duration_s: Optional[float] = None  # None = no limit

    # Audio
    audio_bitrate_kbps: int = 128

    # File
    max_file_size_mb: Optional[float] = None  # None = no limit

    @property
    def needs_transcode(self) -> bool:
        """True when the profile imposes constraints that may require re-encoding."""
        return self.max_bitrate_kbps is not None or self.video_fps is not None


# ---------------------------------------------------------------------------
# Profiles
# ---------------------------------------------------------------------------

PROFILES: dict[str, PlatformProfile] = {
    # YouTube Shorts — no bitrate limit; upload the highest-quality master.
    "youtube": PlatformProfile(
        name="youtube",
        max_bitrate_kbps=None,
        video_fps=None,
        max_duration_s=60,
        audio_bitrate_kbps=192,
        max_file_size_mb=None,
    ),
    # Instagram Reels — recommended ≤3.5 Mbps, 30 fps, ≤100 MB.
    "instagram": PlatformProfile(
        name="instagram",
        max_bitrate_kbps=3500,
        video_fps=30,
        max_duration_s=90,
        audio_bitrate_kbps=128,
        max_file_size_mb=100,
    ),
    # TikTok — very lenient (287.6 MB hard limit); enforce 30 fps for consistency.
    "tiktok": PlatformProfile(
        name="tiktok",
        max_bitrate_kbps=None,
        video_fps=30,
        max_duration_s=600,
        audio_bitrate_kbps=128,
        max_file_size_mb=287,
    ),
    # Facebook Reels — recommended ≤4 Mbps, 30 fps.
    "facebook": PlatformProfile(
        name="facebook",
        max_bitrate_kbps=4000,
        video_fps=30,
        max_duration_s=90,
        audio_bitrate_kbps=128,
        max_file_size_mb=None,
    ),
}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_profile(platform: str) -> PlatformProfile:
    """Return the profile for *platform*, falling back to a permissive default."""
    profile = PROFILES.get(platform.lower())
    if profile is None:
        logger.warning(
            f"render_profiles: No profile for '{platform}', using default (no constraints)."
        )
        return PlatformProfile(name=platform)
    return profile


def prepare_for_platform(
    source_path: Path,
    platform: str,
    output_dir: Optional[Path] = None,
) -> tuple[Path, bool]:
    """Ensure *source_path* meets *platform* requirements.

    Returns ``(path, is_temp)`` where *is_temp* is ``True`` when a new
    transcoded file was created (caller must delete it after upload).
    Returns ``(source_path, False)`` when no transcode is needed.
    """
    profile = get_profile(platform)

    if not profile.needs_transcode:
        logger.debug(f"render_profiles: '{platform}' — using master file as-is.")
        return source_path, False

    out_dir = output_dir or source_path.parent
    out_path = out_dir / f"{source_path.stem}_{platform}.mp4"

    logger.info(
        f"render_profiles: Transcoding for '{platform}' "
        f"(max_bitrate={profile.max_bitrate_kbps}kbps, fps={profile.video_fps}) → {out_path.name}"
    )

    cmd = ["ffmpeg", "-y", "-i", str(source_path)]

    # Video codec + constraints
    cmd += ["-c:v", "libx264", "-preset", "fast"]

    if profile.max_bitrate_kbps is not None:
        bufsize_kbps = profile.max_bitrate_kbps * 2
        cmd += [
            "-maxrate", f"{profile.max_bitrate_kbps}k",
            "-bufsize", f"{bufsize_kbps}k",
        ]

    if profile.video_fps is not None:
        cmd += ["-r", str(profile.video_fps)]

    # Pixel format & stream mapping
    cmd += ["-pix_fmt", "yuv420p"]

    # Audio
    cmd += [
        "-c:a", "aac",
        "-b:a", f"{profile.audio_bitrate_kbps}k",
        "-ar", "44100",
        "-ac", "2",
    ]

    # Streaming-friendly container
    cmd += ["-movflags", "+faststart", str(out_path)]

    result = subprocess.run(cmd, capture_output=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"render_profiles: FFmpeg transcode failed for '{platform}': "
            f"{result.stderr.decode(errors='replace')}"
        )

    # Warn if file size exceeds platform limit
    if profile.max_file_size_mb is not None:
        size_mb = out_path.stat().st_size / (1024 * 1024)
        if size_mb > profile.max_file_size_mb:
            logger.warning(
                f"render_profiles: '{platform}' output is {size_mb:.1f} MB "
                f"(limit {profile.max_file_size_mb} MB). Consider shorter clips."
            )

    logger.success(f"render_profiles: '{platform}' ready → {out_path.name}")
    return out_path, True
