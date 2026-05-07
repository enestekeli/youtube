"""
FFmpeg wrapper utilities
"""

import subprocess
import os
from pathlib import Path
from typing import List
from loguru import logger
import cv2
import numpy as np

from config.settings import settings


class FFmpegError(Exception):
    """Custom exception for FFmpeg errors"""
    pass


def run_ffmpeg(args: List[str], check: bool = True, timeout: int = None) -> subprocess.CompletedProcess:
    """
    Run FFmpeg command

    Args:
        args: FFmpeg arguments
        check: Raise exception on error
        timeout: Timeout in seconds (None = use default from settings)

    Returns:
        CompletedProcess object
    """
    from config.settings import settings

    if timeout is None:
        timeout = int(settings.ffmpeg_default_timeout_sec)

    cmd = ["ffmpeg", "-y"]
    
    # Enable hardware acceleration if GPU mode is active
    if getattr(settings, "use_gpu", False) and not getattr(settings, "cpu_only_mode", False):
        cmd.extend(["-hwaccel", "auto"])
        
    cmd.extend(args)
    logger.info(f"FFmpeg command: {' '.join(cmd)}")
    logger.debug(f"FFmpeg timeout: {timeout}s")

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=check,
            timeout=timeout
        )
        return result
    except subprocess.TimeoutExpired:
        logger.error(f"FFmpeg timeout after {timeout}s")
        raise FFmpegError(f"FFmpeg timeout after {timeout}s")
    except subprocess.CalledProcessError as e:
        logger.error(f"FFmpeg error: {e.stderr}")
        raise FFmpegError(f"FFmpeg failed: {e.stderr}")


def run_ffprobe(args: List[str], timeout: int = 30) -> str:
    """
    Run FFprobe command

    Args:
        args: FFprobe arguments
        timeout: Timeout in seconds (default 30s for quick metadata queries)

    Returns:
        Command output
    """
    cmd = ["ffprobe"] + args
    logger.debug(f"Running FFprobe: {' '.join(cmd)} (timeout={timeout}s)")

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True,
            timeout=timeout
        )
        return result.stdout.strip()
    except subprocess.TimeoutExpired:
        logger.error(f"FFprobe timeout after {timeout}s")
        raise FFmpegError(f"FFprobe timeout after {timeout}s")
    except subprocess.CalledProcessError as e:
        logger.error(f"FFprobe error: {e.stderr}")
        raise FFmpegError(f"FFprobe failed: {e.stderr}")


def get_video_duration(video_path: Path) -> float:
    """Get video duration in seconds"""
    output = run_ffprobe([
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(video_path)
    ])
    return float(output)


def extract_audio(video_path: Path, output_path: Path):
    """Extract audio from video"""
    run_ffmpeg([
        "-i", str(video_path),
        "-vn",
        "-acodec", "pcm_s16le",
        "-ar", "44100",
        "-ac", "2",
        str(output_path)
    ])


def mix_audio(
    narration_path: Path,
    music_path: Path,
    output_path: Path,
    narration_volume: float = None,
    music_volume: float = None,
):
    """
    Mix narration and background music using Sidechain Compression (Ducking)
    
    Args:
        narration_path: Path to narration audio
        music_path: Path to background music
        output_path: Output path
        narration_volume: Narration volume (0.0-1.0)
        music_volume: Music volume (0.0-1.0)
    """
    if narration_volume is None:
        narration_volume = float(settings.narration_volume)
    if music_volume is None:
        music_volume = float(settings.music_volume)
    
    # Professional mixing with SIDECHAIN COMPRESSION (Ducking)
    # 1. Prepare narration [narr]
    # 2. Prepare music [music]
    # 3. Use 'sidechaincompress' on [music] triggered by [narr] -> [ducked_music]
    # 4. Mix [ducked_music] and [narr]
    music_delay_ms = max(0, int(getattr(settings, "audio_music_delay_ms", 1200)))
    music_delay_filter = f",adelay={music_delay_ms}:all=1" if music_delay_ms > 0 else ""

    run_ffmpeg([
        "-i", str(narration_path),
        "-stream_loop", "-1",
        "-i", str(music_path),
        "-filter_complex",
        f"[0:a]aresample={settings.audio_sample_rate},volume={narration_volume},asplit=2[narr][trigger];"
        f"[1:a]aresample={settings.audio_sample_rate},volume={music_volume}{music_delay_filter}[music];"
        f"[music][trigger]sidechaincompress=threshold={settings.ffmpeg_audio_sidechain_threshold}:"
        f"ratio={settings.ffmpeg_audio_sidechain_ratio}:"
        f"attack={settings.ffmpeg_audio_sidechain_attack_ms}:"
        f"release={settings.ffmpeg_audio_sidechain_release_ms}[ducked_music];"
        f"[narr][ducked_music]amix=inputs=2:duration=first:dropout_transition=0:weights=1 1,"
        f"loudnorm=I={settings.ffmpeg_audio_loudnorm_i}:TP={settings.ffmpeg_audio_loudnorm_tp}[aout]",
        "-map", "[aout]",
        "-c:a", "pcm_s16le",
        "-ar", str(settings.audio_sample_rate),
        "-ac", "2",
        str(output_path)
    ])



def extract_frame(video_path: Path, timestamp: float, output_path: Path):
    """Extract a single frame at timestamp"""
    run_ffmpeg([
        "-ss", str(timestamp),
        "-i", str(video_path),
        "-frames:v", "1",
        str(output_path)
    ])


def extract_frames_range(
    video_path: Path,
    start_time: float,
    end_time: float,
    fps: float,
    output_dir: Path,
) -> List[Path]:
    """
    Extract frames from a video segment at a specific FPS.
    
    Args:
        video_path: Path to source video
        start_time: Start timestamp in seconds
        end_time: End timestamp in seconds
        fps: Frames per second to extract
        output_dir: Directory to save extracted frames
        
    Returns:
        List of paths to extracted frames
    """
    if not output_dir.exists():
        output_dir.mkdir(parents=True, exist_ok=True)
        
    # Generate output pattern
    # We use %05d.jpg to ensure correct sorting
    output_pattern = output_dir / "frame_%05d.jpg"
    
    duration = end_time - start_time
    if duration <= 0:
        return []
        
    run_ffmpeg([
        "-ss", str(start_time),
        "-t", str(duration),
        "-i", str(video_path),
        "-vf", f"fps={fps}",
        str(output_pattern)
    ])
    
    # Return list of created files
    return sorted(list(output_dir.glob("frame_*.jpg")))



def _center_crop_frame(frame: np.ndarray, target_w: int, target_h: int) -> np.ndarray:
    """Scale to target_h then center-crop target_w to approximate render geometry."""
    h, w = frame.shape[:2]
    if h <= 0 or w <= 0:
        return frame
    scale = float(target_h) / float(h)
    scaled_w = max(2, int(round((w * scale) / 2.0) * 2))
    resized = cv2.resize(frame, (scaled_w, target_h), interpolation=cv2.INTER_LANCZOS4)
    if scaled_w <= target_w:
        return resized
    x0 = max(0, int((scaled_w - target_w) / 2))
    return resized[:, x0:x0 + target_w]


def _detect_black_bar_ratio(gray: np.ndarray, from_top: bool = True, max_ratio: float = None) -> float:
    """Estimate static black bar ratio from top or bottom via row luminance scan."""
    from config.settings import settings
    if max_ratio is None:
        max_ratio = float(settings.ffmpeg_scene_detect_black_max_ratio)
    h, _ = gray.shape[:2]
    max_rows = int(h * max_ratio)
    rows = range(max_rows) if from_top else range(h - 1, h - max_rows - 1, -1)
    count = 0
    for y in rows:
        row = gray[y, :]
        if (
            float(np.mean(row)) < float(settings.ffmpeg_scene_detect_black_mean_max)
            and float(np.std(row)) < float(settings.ffmpeg_scene_detect_black_std_max)
        ):
            count += 1
        else:
            # tolerate a couple noisy rows inside bar
            if count > 0 and count % 3 != 0:
                count += 1
            else:
                break
    return float(count) / float(h)


def _detect_bottom_text_band_ratio(gray: np.ndarray) -> float:
    """Estimate lower text/subtitle band height via bright-pixel row projection (non-OCR)."""
    from config.settings import settings
    h, w = gray.shape[:2]
    y0 = int(h * float(settings.ffmpeg_scene_detect_text_roi_start))
    y1 = int(h * float(settings.ffmpeg_scene_detect_text_roi_end))
    if y1 <= y0:
        return 0.0

    roi = gray[y0:y1, :]
    # Highlight likely subtitle/watermark glyphs (white/yellow/cyan overlays)
    bright = (roi > int(settings.ffmpeg_scene_detect_bright_min)).astype(np.uint8)
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 2))
    bright = cv2.morphologyEx(bright, cv2.MORPH_OPEN, k)

    row_ratio = np.mean(bright, axis=1)
    # dynamic threshold to adapt to scene brightness
    thr = max(0.008, float(np.percentile(row_ratio, 85)) * 0.65)
    rows = np.where(row_ratio >= thr)[0]
    if rows.size == 0:
        return 0.0

    first = int(rows.min()) + y0
    # add small safety margin above detected first subtitle row
    first = max(0, first - int(h * float(settings.ffmpeg_scene_detect_text_margin)))
    return float(h - first) / float(h)


def estimate_overlay_cleanup_ratios(
    video_path: Path,
    segments: List[tuple[float, float]],
    target_w: int,
    target_h: int,
    default_top_ratio: float,
    default_bottom_ratio: float,
    sample_count: int = 8,
) -> tuple[float, float]:
    """
    Adaptive estimate for top/bottom cleanup bands.
    Falls back to defaults if probing fails.
    """
    try:
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            return default_top_ratio, default_bottom_ratio

        fps = cap.get(cv2.CAP_PROP_FPS)
        if fps <= 0:
            fps = float(settings.ffmpeg_target_fps)

        probe_segment = segments[0] if segments else (0.0, min(30.0, get_video_duration(video_path)))
        s0, e0 = probe_segment
        if e0 <= s0:
            e0 = s0 + 3.0

        n = max(3, int(sample_count))
        ts = np.linspace(s0, e0, n)

        top_vals: List[float] = []
        bottom_vals: List[float] = []

        for t in ts:
            frame_idx = int(max(0.0, t) * fps)
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue

            proc = _center_crop_frame(frame, target_w, target_h)
            gray = cv2.cvtColor(proc, cv2.COLOR_BGR2GRAY)

            top_black = _detect_black_bar_ratio(gray, from_top=True)
            bottom_black = _detect_black_bar_ratio(gray, from_top=False)
            bottom_text = _detect_bottom_text_band_ratio(gray)

            top_vals.append(top_black)
            bottom_vals.append(max(bottom_black, bottom_text))

        cap.release()

        if not top_vals or not bottom_vals:
            return default_top_ratio, default_bottom_ratio

        top_ratio = float(np.median(np.array(top_vals)))
        bottom_ratio = float(
            np.percentile(np.array(bottom_vals), float(settings.ffmpeg_overlay_bottom_percentile))
        )

        # Keep sane operational bounds
        top_ratio = min(
            max(top_ratio, float(settings.ffmpeg_overlay_top_min)),
            float(settings.ffmpeg_overlay_top_max),
        )
        bottom_ratio = min(
            max(bottom_ratio, float(settings.ffmpeg_overlay_bottom_min)),
            float(settings.ffmpeg_overlay_bottom_max),
        )

        # Never go below configured floor (user intent)
        top_ratio = max(top_ratio, default_top_ratio)
        bottom_ratio = max(bottom_ratio, default_bottom_ratio)

        logger.info(
            f"Adaptive overlay cleanup ratios: top={top_ratio:.3f}, bottom={bottom_ratio:.3f}"
        )
        return top_ratio, bottom_ratio
    except Exception as e:
        logger.warning(f"Adaptive overlay cleanup failed, using static ratios: {e}")
        return default_top_ratio, default_bottom_ratio


def render_high_fidelity_video(
    video_path: Path,
    audio_path: Path,
    subtitle_path: Path,
    output_path: Path,
    segments: List[tuple[float, float]],
    width: int = None,
    height: int = None,
    preset: str = None,
    use_sentence_transitions: bool = False,
    apply_ken_burns: bool = False,
):
    """
    Consolidated Single-Pass High-Fidelity Rendering.
    Combines stitching, scaling, effects, and subtitles into one encoding pass.
    """
    if width is None:
        width = int(settings.video_width)
    if height is None:
        height = int(settings.video_height)
    if preset is None:
        if str(getattr(settings, "performance_profile", "")).lower() == "cpu_strict":
            preset = str(settings.render_preset_cpu_strict)
        else:
            preset = str(settings.video_quality)
    
    if not segments:
        raise ValueError("No segments provided for rendering")

    # Escape path for FFmpeg filter_complex (handle Windows paths with special characters)
    # FFmpeg filter syntax (especially for 'ass' filter on Windows) is extremely picky.
    # The most reliable format is using forward slashes and escaping the drive letter colon.
    sub_path_raw = str(subtitle_path.absolute()).replace('\\', '/')
    # Escape colons (: → \\:) for Windows drive letters
    sub_path_escaped = sub_path_raw.replace(':', '\\:')
    # Escape single quotes if present
    sub_path_escaped = sub_path_escaped.replace("'", r"\'")
    logger.info(f"Subtitle path escaped for ASS filter: {sub_path_escaped}")

    logger.info(f"Rendering high-fidelity video (single-pass, CRF {settings.video_crf})...")
    logger.info(f"Render target resolution: {width}x{height}")

    # Build filter_complex
    v_filters = []
    v_labels = []
    
    num_segments = len(segments)
    split_filter = f"[0:v]split={num_segments}"
    for i in range(num_segments):
        split_filter += f"[s{i}]"
    v_filters.append(split_filter)
    
    # 1. Pre-process each split stream
    
    # V3.0: Smart Crop Logic
    from modules.smart_crop import smart_cropper
    target_fps = int(settings.ffmpeg_target_fps)
    
    # Determine transition type FIRST (needed for min_dur and tpad decisions)
    if num_segments > 1:
        if use_sentence_transitions:
            transition_type = settings.scene_transition_type
            logger.info(f"Sentence-based transitions enabled: using '{transition_type}' between scenes")
        else:
            transition_type = settings.video_transition_type
            logger.info(f"Standard transitions enabled: using '{transition_type}' between scenes")
    else:
        transition_type = "none"

    is_hard_cut = transition_type in ["cut", "none", ""]
    
    # Pre-process segments to align with frame boundaries
    # This prevents one-frame black gaps or jitter on transitions
    aligned_segments = []
    frame_dur = 1.0 / target_fps
    
    for s, e in segments:
        # Round to nearest frame
        s_aligned = round(s / frame_dur) * frame_dur
        e_aligned = round(e / frame_dur) * frame_dur
        
        # Minimum duration: smaller for hard cuts (no overlap needed), larger for transitions
        min_dur = 0.5 if is_hard_cut else float(settings.video_transition_duration) + 0.2
        if (e_aligned - s_aligned) < min_dur:
             e_aligned = s_aligned + min_dur
             
        aligned_segments.append((s_aligned, e_aligned))
    
    for i, (s, e) in enumerate(aligned_segments):
        label = f"v{i}_raw"

        # Get Dynamic X expression for panning
        logger.info(f"FaceFollower: smart_crop setting is {settings.smart_crop}")
        if settings.smart_crop:
            try:
                # Generate dynamic x expression for FFmpeg
                crop_x_expr = smart_cropper.get_dynamic_crop_expr(video_path, s, e, width, height)
                logger.info(f"FaceFollower (Seg {i}): Dynamic tracking enabled.")
            except Exception as err:
                logger.warning(f"FaceFollower failed segment {i}: {err}. Falling back to center.")
                crop_x_expr = f"(iw-{width})/2"
        else:
            crop_x_expr = f"(iw-{width})/2"
            
        tpad_filter = "tpad=stop_mode=clone:stop_duration=1.0," if not is_hard_cut else ""
        
        segment_filter = (
            f"[s{i}]fps={target_fps},trim=start={s}:end={e},setpts=PTS-STARTPTS,"
            f"scale=-2:{height}:flags=lanczos,crop={width}:{height}:'{crop_x_expr}':0,"
            f"setsar=1:1,"
            f"{tpad_filter}"
            f"format=yuv420p[{label}]"
        )
        v_filters.append(segment_filter)
        v_labels.append(label)

    # 2. Chain transitions (Concat or Xfade)
    if num_segments == 1:
        v_filters.append(f"[{v_labels[0]}]copy[vstitched]")
    else:
        if is_hard_cut:
            # Simple concatenation (Hard Cut) + setpts reset for clean monotonic timestamps
            concat_parts = "".join([f"[{lbl}]" for lbl in v_labels])
            v_filters.append(f"{concat_parts}concat=n={num_segments}:v=1:a=0[vstitched_raw]")
            v_filters.append("[vstitched_raw]setpts=PTS-STARTPTS[vstitched]")
            last_label = "vstitched"
        else:
            # XFADE Transition Logic
            current_offset = 0.0
            transition_dur = settings.video_transition_duration
            transition_eps = 1e-3

            last_label = v_labels[0]
            durations = [e - s for s, e in aligned_segments]

            for i in range(1, num_segments):
                next_label = v_labels[i]
                prev_segment_dur = max(0.0, float(durations[i - 1]))
                next_segment_dur = max(0.0, float(durations[i]))
                effective_transition = min(
                    float(transition_dur),
                    max(0.0, prev_segment_dur - transition_eps),
                    max(0.0, next_segment_dur - transition_eps),
                )
                if effective_transition < float(transition_dur):
                    logger.warning(
                        "Transition clamped for short segment pair "
                        f"(pair={i-1}->{i}, configured={float(transition_dur):.3f}s, "
                        f"effective={effective_transition:.3f}s, "
                        f"prev_dur={prev_segment_dur:.3f}s, next_dur={next_segment_dur:.3f}s)"
                    )
                current_offset += max(0.0, prev_segment_dur - effective_transition)
                output_label = f"vchain_{i}" if i < num_segments - 1 else "vstitched"
                v_filters.append(
                    f"[{last_label}][{next_label}]xfade=transition={transition_type}:"
                    f"duration={effective_transition:.3f}:offset={current_offset:.3f}[{output_label}]"
                )
                last_label = output_label

    # 3. Optional non-OCR cleanup for burned-in source overlays (watermark/subtitle bands)
    pre_effect_label = "vstitched"
    if settings.source_overlay_cleanup:
        top_ratio = min(max(settings.source_overlay_top_ratio, 0.0), 0.30)
        bottom_ratio = min(max(settings.source_overlay_bottom_ratio, 0.0), 0.35)
        if getattr(settings, "source_overlay_adaptive", False):
            top_ratio, bottom_ratio = estimate_overlay_cleanup_ratios(
                video_path=video_path,
                segments=segments,
                target_w=width,
                target_h=height,
                default_top_ratio=top_ratio,
                default_bottom_ratio=bottom_ratio,
                sample_count=getattr(settings, "source_overlay_adaptive_samples", 8),
            )

        v_filters.append(
            f"[vstitched]"
            f"drawbox=x=0:y=0:w=iw:h=ih*{top_ratio:.3f}:color=black@1:t=fill,"
            f"drawbox=x=0:y=ih*(1-{bottom_ratio:.3f}):w=iw:h=ih*{bottom_ratio:.3f}:color=black@1:t=fill"
            f"[vclean]"
        )
        pre_effect_label = "vclean"

    # 3b. Ken Burns slow zoom for low-energy / static clips
    if apply_ken_burns:
        zoom_rate = float(getattr(settings, "clip_energy_ken_burns_zoom_rate", 0.00025))
        zoom_max = float(getattr(settings, "clip_energy_ken_burns_zoom_max", 1.08))
        kb_label = "vkb"
        v_filters.append(
            f"[{pre_effect_label}]zoompan="
            f"z='min(zoom+{zoom_rate},\"{zoom_max}\")'"
            f":x='iw/2-(iw/zoom/2)'"
            f":y='ih/2-(ih/zoom/2)'"
            f":d=1:ow={width}:oh={height}:fps={target_fps}"
            f"[{kb_label}]"
        )
        pre_effect_label = kb_label
        logger.info(f"Ken Burns zoom applied (rate={zoom_rate}, max={zoom_max}x)")

    # 4. Apply subtitles + post effects.
    # CPU-only mode uses a lighter chain to reduce render time while preserving readability.

    # Define color grading filter based on type
    color_filter = ""
    if settings.video_filter_enabled and settings.video_filter_strength > 0:
        strength = settings.video_filter_strength
        filter_map = {
            # Professional cinematic grade: warmth + contrast + saturation + subtle sharpen
            "cinematic": (
                f"colortemperature=temperature={6500 + int(strength*400)},"  # Warm film tone
                f"eq=contrast={1.0 + strength*0.2}:saturation={1.0 + strength*0.15}:gamma={1.0 - strength*0.05},"  # Rich colors
                f"unsharp=luma_msize_x=5:luma_msize_y=5:luma_amount={strength*0.3}"  # Micro clarity
            ),
            "vibrance": f"eq=saturation={1.0 + strength}:contrast={1.0 + strength*0.5}",
            "vintage": f"eq=contrast={1.0 + strength*0.1}:saturation={1.0 - strength*0.3}:gamma={1.0 + strength*0.1}",
            "warm": f"colortemperature=temperature={6800 + int(strength*1200)}",
            "cool": f"colortemperature=temperature={4800 - int(strength*800)}",
            "sharp": f"unsharp=luma_msize_x=5:luma_msize_y=5:luma_amount={strength}",
            "dreamy": f"gblur=sigma={strength*4},eq=brightness={strength*0.25}",
            "vignette": "vignette='PI/4'",
            "high_contrast": f"eq=contrast={1.0 + strength*1.25}:brightness={-strength*0.1}",
            "moody": f"eq=contrast={1.0 + strength*0.2}:saturation={1.0 - strength*0.5}:brightness={-strength*0.1}",
        }
        color_filter = filter_map.get(settings.video_filter_type, "")
        if color_filter:
            color_filter = f",{color_filter}"
            logger.info(f"Applying '{settings.video_filter_type}' color grading filter (strength={strength})")

    if settings.cpu_only_mode and settings.cpu_light_effects:
        v_filters.append(
            f"[{pre_effect_label}]ass=filename='{sub_path_escaped}',"
            f"eq=contrast={settings.ffmpeg_effect_contrast_light}:"
            f"saturation={settings.ffmpeg_effect_saturation_light}:"
            f"brightness={settings.ffmpeg_effect_brightness_light},"
            f"unsharp=3:3:{settings.ffmpeg_effect_unsharp_luma_light}:3:3:0.0"
            f"{color_filter}[vout]"
        )
    else:
        v_filters.append(
            f"[{pre_effect_label}]ass=filename='{sub_path_escaped}',"
            f"eq=contrast={settings.ffmpeg_effect_contrast_full}:"
            f"saturation={settings.ffmpeg_effect_saturation_full}:"
            f"brightness={settings.ffmpeg_effect_brightness_full},"
            f"unsharp=3:3:{settings.ffmpeg_effect_unsharp_luma_full}:3:3:{settings.ffmpeg_effect_unsharp_luma_full},"
            f"vignette={settings.ffmpeg_effect_vignette_full}"
            f"{color_filter}[vout]"
        )

    if settings.render_effects_parallel_prep:
        filter_parts = list(v_filters)
        concat_filter = ";".join(filter_parts)
    else:
        concat_filter = ";".join(v_filters)

    args = [
        "-i", str(video_path),
        "-i", str(audio_path),
        "-filter_complex", concat_filter,
        "-map", "[vout]",
        "-map", "1:a:0",
    ]

    # Issue #15: GPU Acceleration
    effective_use_gpu = (settings.use_gpu and not getattr(settings, "cpu_only_mode", False))
    if settings.use_gpu and getattr(settings, "cpu_only_mode", False):
        logger.warning("GPU requested but cpu_only_mode=True; forcing CPU encoder path.")

    if effective_use_gpu:
        logger.info(f"Using GPU Encoder: {settings.gpu_encoder}")
        video_codec = settings.gpu_encoder

        if "nvenc" in settings.gpu_encoder:
            # NVIDIA NVENC: software decode → hardware encode (no -hwaccel needed)
            args.extend([
                "-c:v", video_codec,
                "-preset", "p6",          # NVENC quality preset p1 (fast) – p7 (slow)
                "-tune", "hq",
                "-rc", "vbr",
                "-cq", str(settings.video_crf),
                "-b:v", "12M",            # Minimum bitrate for YouTube quality
                "-maxrate", "20M",
                "-bufsize", "16M",
            ])
        elif "qsv" in settings.gpu_encoder:
            # Intel Quick Sync: software decode → QSV encode.
            # No -hwaccel required for this encode-only path.
            # QSV uses -global_quality (1–51, lower = better) instead of -crf.
            args.extend([
                "-c:v", video_codec,
                "-preset", "medium",      # QSV preset: veryfast..veryslow
                "-global_quality", str(settings.video_crf),
                "-look_ahead", "1",       # Rate-control look-ahead for better quality
            ])
        elif "vaapi" in settings.gpu_encoder:
            # VAAPI (Linux AMD/Intel) requires hwupload inside filter_complex,
            # which is incompatible with the current filter graph architecture.
            # Fall back to CPU and warn clearly.
            logger.warning(
                f"GPU encoder '{video_codec}' (VAAPI) requires hwupload in "
                "filter_complex — not supported with the current filter graph. "
                "Falling back to CPU encoder (libx264)."
            )
            configured_threads = int(settings.ffmpeg_threads)
            effective_threads = configured_threads if configured_threads > 0 else min(max(1, os.cpu_count() or 1), 8)
            args.extend([
                "-c:v", "libx264",
                "-preset", preset,
                "-crf", str(settings.video_crf),
                "-profile:v", settings.video_profile,
                "-level", settings.video_level,
                "-threads", str(effective_threads),
            ])
            if settings.video_tune:
                args.extend(["-tune", settings.video_tune])
        else:
            # Unknown encoder — pass as-is and let FFmpeg validate.
            logger.warning(
                f"Unknown GPU encoder '{video_codec}' — passing -c:v only. "
                "Verify the encoder name matches an FFmpeg-supported codec."
            )
            args.extend(["-c:v", video_codec])
    else:
        # CPU Encoding (libx264)
        configured_threads = int(settings.ffmpeg_threads)
        effective_threads = configured_threads if configured_threads > 0 else min(max(1, os.cpu_count() or 1), 8)
        args.extend([
             "-c:v", "libx264",
             "-preset", preset,
             "-crf", str(settings.video_crf),
             "-profile:v", settings.video_profile,
             "-level", settings.video_level,
             "-threads", str(effective_threads),
        ])
        if settings.video_tune:
            args.extend(["-tune", settings.video_tune])
            
    args.extend([
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        "-c:a", "aac",
        "-b:a", settings.audio_bitrate,
        "-ar", str(settings.audio_sample_rate),
        "-ac", "2",
        # Use -shortest only if video is significantly longer than audio
        # For precision sync, we prefer matching the exact duration
        str(output_path)
    ])

    run_ffmpeg(args)


# apply_effects is deprecated. Use render_high_fidelity_video.

def render_final_video(
    video_path: Path,
    audio_path: Path,
    subtitle_path: Path,
    output_path: Path,
    segments: List[tuple[float, float]],
    width: int = None,
    height: int = None,
    preset: str = None,
    use_sentence_transitions: bool = False,
    apply_ken_burns: bool = False,
):
    """
    Renders the final video by combining video segments, audio, subtitles, and applying effects.
    This function acts as a wrapper for render_high_fidelity_video, providing a unified
    interface for the final video generation step.

    Args:
        video_path: Path to the source video file.
        audio_path: Path to the mixed audio file.
        subtitle_path: Path to the generated subtitle file (.ass).
        output_path: Path where the final video will be saved.
        segments: A list of (start_time, end_time) tuples for video segments to include.
        width: Desired output video width.
        height: Desired output video height.
        preset: x264 preset for encoding speed vs. compression efficiency (e.g., "slow", "medium", "fast").
        apply_ken_burns: Apply slow zoom-in effect on low-energy/static clips.
    """
    render_high_fidelity_video(
        video_path=video_path,
        audio_path=audio_path,
        subtitle_path=subtitle_path,
        output_path=output_path,
        segments=segments,
        width=width,
        height=height,
        preset=preset,
        use_sentence_transitions=use_sentence_transitions,
        apply_ken_burns=apply_ken_burns,
    )




