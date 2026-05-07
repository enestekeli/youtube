"""
OCR processing for text detection in video frames
"""

import os
# Suppress noisy MediaPipe/TensorFlow logs
os.environ["TF_CPP_MIN_LOG_LEVEL"] = "3"
os.environ["ABSL_LOG_LEVEL"] = "3"

from pathlib import Path
from typing import List, Optional, Dict
import asyncio
import shutil
import gc

from PIL import Image, ImageOps, ImageEnhance, ImageFilter
from loguru import logger

from config.settings import settings
from utils.exceptions import ResourceError

from utils.ffmpeg_wrapper import get_video_duration


class OCRProcessor:
    """OCR processor for finding clean video frames"""

    def __init__(self):
        self.data_dir = settings.data_dir
        self.data_dir.mkdir(exist_ok=True)
        self._debug_saved = 0
        self._scene_change_cache = {}  # Cache scene analysis results
        self._preprocess_warned = False
        self._ensure_tesseract_available()

    def _ensure_tesseract_available(self) -> None:
        """
        Fail fast at startup when OCR is enabled but Tesseract is missing.
        """
        if str(settings.ocr_mode).lower() == "off":
            return
        if shutil.which("tesseract"):
            return
        raise ResourceError(
            "Tesseract binary not found in PATH. Install Tesseract or set OCR_MODE=off."
        )

    @staticmethod
    def _clamp(value: float, min_value: float, max_value: float) -> float:
        return max(min_value, min(max_value, value))

    def _validated_preprocess_params(self) -> dict:
        """
        Clamp OCR preprocessing params to safe ranges to prevent image blowout.
        """
        contrast = self._clamp(float(settings.ocr_preprocess_contrast), 0.8, 1.8)
        unsharp_radius = self._clamp(float(settings.ocr_preprocess_unsharp_radius), 0.0, 4.0)
        unsharp_percent = int(self._clamp(float(settings.ocr_preprocess_unsharp_percent), 0.0, 220.0))
        unsharp_threshold = int(self._clamp(float(settings.ocr_preprocess_unsharp_threshold), 0.0, 20.0))

        changed = (
            contrast != float(settings.ocr_preprocess_contrast)
            or unsharp_radius != float(settings.ocr_preprocess_unsharp_radius)
            or unsharp_percent != int(settings.ocr_preprocess_unsharp_percent)
            or unsharp_threshold != int(settings.ocr_preprocess_unsharp_threshold)
        )
        if changed and not self._preprocess_warned:
            logger.warning(
                "OCR preprocess params were clamped for safety: "
                f"contrast={contrast}, unsharp_radius={unsharp_radius}, "
                f"unsharp_percent={unsharp_percent}, unsharp_threshold={unsharp_threshold}"
            )
            self._preprocess_warned = True

        return {
            "contrast": contrast,
            "unsharp_radius": unsharp_radius,
            "unsharp_percent": unsharp_percent,
            "unsharp_threshold": unsharp_threshold,
        }

    def calculate_adaptive_interval(self, video_path: Path, audio_duration: float) -> float:
        """
        Calculate optimal OCR interval based on video characteristics

        Args:
            video_path: Path to video file
            audio_duration: Audio duration (determines scan region)

        Returns:
            Optimal interval in seconds (0.3 - 1.0)
        """
        if not settings.ocr_use_adaptive_interval:
            # Feature flag disabled - use static interval
            return settings.ocr_interval

        # Check cache
        cache_key = str(video_path)
        if cache_key in self._scene_change_cache:
            scene_changes = self._scene_change_cache[cache_key]
        else:
            # Detect scene changes using FFmpeg scdet filter
            scene_changes = self._detect_scene_changes(video_path, audio_duration)
            self._scene_change_cache[cache_key] = scene_changes

        # Calculate scene change rate (changes per minute)
        scan_duration = min(
            audio_duration + float(settings.ocr_adaptive_scan_buffer_sec),
            float(settings.ocr_adaptive_scan_cap_sec),
        )
        scene_rate = (scene_changes / scan_duration) * 60.0

        # Determine interval based on scene rate
        if scene_rate > float(settings.ocr_adaptive_high_motion_rate):
            interval = float(settings.ocr_adaptive_interval_high)
            category = "high-motion"
        elif scene_rate > float(settings.ocr_adaptive_medium_motion_rate):
            interval = float(settings.ocr_adaptive_interval_medium)
            category = "medium-motion"
        else:
            interval = float(settings.ocr_adaptive_interval_low)
            category = "low-motion"

        logger.info(
            f"Adaptive OCR: {scene_changes} scene changes in {scan_duration:.1f}s "
            f"({scene_rate:.1f}/min) → {category} → interval={interval}s"
        )

        return interval

    def _detect_scene_changes(self, video_path: Path, max_duration: float) -> int:
        """
        Detect number of scene changes using FFmpeg scene detection filter

        Args:
            video_path: Path to video file
            max_duration: Max duration to analyze

        Returns:
            Number of scene changes detected
        """
        import subprocess
        import re

        try:
            # FFmpeg scene detection: scdet filter
            # threshold=0.4 = medium sensitivity (0.0-1.0)
            cmd = [
                "ffmpeg",
                "-i", str(video_path),
                "-t", str(max_duration),
                "-vf", f"select='gt(scene,{settings.ocr_scene_detect_threshold})',showinfo",
                "-f", "null",
                "-"
            ]

            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="ignore",
                timeout=int(settings.ocr_scene_detect_timeout_sec)
            )

            # Parse stderr for scene change markers
            # Example: "[Parsed_showinfo_1 @ ...] n:42 pts:... scene:0.65"
            matches = re.findall(r'scene:([\d.]+)', result.stderr)

            # Count scenes above threshold (0.4)
            scene_count = sum(1 for score in matches if float(score) > float(settings.ocr_scene_detect_threshold))

            logger.debug(f"Scene detection: found {scene_count} changes in {max_duration:.1f}s")
            return scene_count

        except subprocess.TimeoutExpired:
            logger.warning("Scene detection timeout - using default interval")
            return int(settings.ocr_scene_detect_fallback_changes)
        except Exception as e:
            logger.warning(f"Scene detection failed: {e} - using default interval")
            return int(settings.ocr_scene_detect_fallback_changes)

    def _maybe_save_debug_frame(self, frame_path: Path, ts: float, text: str, tag: str) -> bool:
        """
        Save OCR debug frames when enabled. Returns True if frame was moved.
        """
        if not settings.ocr_debug_frames:
            return False

        if self._debug_saved >= settings.ocr_debug_max_frames:
            return False

        debug_dir = self.data_dir / "ocr_debug"
        debug_dir.mkdir(parents=True, exist_ok=True)

        safe_tag = tag.replace(" ", "_")
        dest = debug_dir / f"{safe_tag}_{ts:.3f}.jpg"
        if dest.exists():
            dest.unlink()
        frame_path.rename(dest)

        text_path = debug_dir / f"{safe_tag}_{ts:.3f}.txt"
        try:
            text_path.write_text(text, encoding="utf-8", errors="ignore")
        except Exception:
            pass

        self._debug_saved += 1
        return True

    def _apply_temporal_filter(self, results: List[Dict], interval: float) -> List[Dict]:
        """
        Apply temporal consistency check to reduce false positives.
        Only mark frames as dirty if text appears in consecutive frames.

        Args:
            results: List of {ts, clean} dicts
            interval: Frame sampling interval

        Returns:
            Filtered results with temporal consistency applied
        """
        if len(results) < 2:
            return results

        temporal_window = settings.ocr_temporal_window  # Default: 1.0s
        filtered = []

        for i, res in enumerate(results):
            if res["clean"]:
                # Clean frame - keep as is
                filtered.append(res)
            else:
                # Dirty frame - verify with neighbors
                ts = res["ts"]
                has_neighbor = False

                # Check previous frame
                if i > 0:
                    prev = results[i - 1]
                    if not prev["clean"] and abs(prev["ts"] - ts) <= temporal_window:
                        has_neighbor = True

                # Check next frame
                if not has_neighbor and i < len(results) - 1:
                    next_res = results[i + 1]
                    if not next_res["clean"] and abs(next_res["ts"] - ts) <= temporal_window:
                        has_neighbor = True

                if has_neighbor:
                    # Confirmed dirty (appears in consecutive frames)
                    filtered.append(res)
                    logger.debug(f"Temporal filter: Confirmed text at {ts:.3f}s (consecutive detection)")
                else:
                    # Isolated detection - likely false positive
                    filtered.append({"ts": ts, "clean": True})
                    logger.debug(f"Temporal filter: Rejected isolated detection at {ts:.3f}s")

        # Log filtering stats
        original_dirty = sum(1 for r in results if not r["clean"])
        filtered_dirty = sum(1 for r in filtered if not r["clean"])
        rejected = original_dirty - filtered_dirty

        if rejected > 0:
            logger.info(f"Temporal filter: Rejected {rejected} isolated detections (false positives)")

        return filtered
    
    def generate_sample_timestamps(self, duration: float) -> List[float]:
        """
        Generate timestamps for frame sampling
        
        Args:
            duration: Audio duration in seconds (NOT video duration!)
            
        Returns:
            List of timestamps
        """
        # Scan frames every 0.5 seconds (high resolution)
        interval = float(settings.ocr_generate_timestamps_interval)
        timestamps = []
        t = 0.0
        while t < duration and t < float(settings.ocr_generate_timestamps_cap_sec):
            timestamps.append(t)
            t += interval
        
        # Add final timestamp
        timestamps.append(round(duration, 3))
        
        logger.info(f"Generated {len(timestamps)} sample timestamps")
        logger.debug(f"Timestamp range: {timestamps[0]:.3f}s - {timestamps[-1]:.3f}s")
        return timestamps
    
    def extract_frames_batch(
        self,
        video_path: Path,
        interval: float = 0.5,
        max_duration: Optional[float] = None,
        start: float = 0.0,
        session_id: Optional[str] = None
    ) -> List[tuple[float, Path]]:
        """
        Extract frames from video in a single high-speed batch.
        Uses the 'fps' filter (e.g. fps=2 for 0.5s intervals).
        """
        info = f"Rapid extracting frames (interval: {interval}s"
        if max_duration is not None:
            info += f", max_duration: {max_duration}s"
        if start and start > 0:
            info += f", start: {start}s"
        if session_id:
            info += f", session: {session_id}"
        info += ")..."
        logger.info(info)

        # Ensure isolated temp dir
        if session_id:
            session_root = self.data_dir / f"ocr_{session_id}"
        else:
            session_root = self.data_dir

        temp_dir = session_root / "temp_frames"
        if temp_dir.exists():
            import shutil
            shutil.rmtree(temp_dir)
        temp_dir.mkdir(parents=True, exist_ok=True)
        
        # ffmpeg -i video.mp4 -vf fps=2 temp_frames/frame_%04d.jpg
        fps = 1.0 / interval
        output_pattern = temp_dir / str(settings.ocr_temp_frames_pattern)
        
        import subprocess
        cmd = ["ffmpeg", "-y"]
        if start and start > 0:
            cmd += ["-ss", str(start)]
        if max_duration is not None:
            cmd += ["-t", str(max_duration)]
        cmd += [
            "-i", str(video_path),
            "-vf", f"fps={fps}",
            "-q:v", "2",
            str(output_pattern)
        ]
        
        logger.debug(f"Running batch extraction: {' '.join(cmd)}")
        subprocess.run(cmd, capture_output=True, check=True)
        
        # Map generated files to timestamps
        files = sorted(list(temp_dir.glob("frame_*.jpg")))
        results = []
        for i, file in enumerate(files):
            if not file.exists():
                logger.warning(f"Missing extracted frame: {file.name} (skipping)")
                continue
            ts = start + (i * interval)
            # Use session root for final frames
            final_path = session_root / f"frame_{ts:.3f}.jpg"
            if final_path.exists():
                final_path.unlink()
            try:
                file.rename(final_path)
            except FileNotFoundError:
                logger.warning(f"Frame disappeared before rename: {file.name} (skipping)")
                continue
            results.append((ts, final_path))
            
        # Cleanup temp dir
        if temp_dir.exists():
            import shutil
            shutil.rmtree(temp_dir)
            
        logger.success(f"Batch extracted {len(results)} frames")
        return results

    async def scan_text_timestamps(
        self,
        video_path: Path,
        interval: Optional[float] = None,
        max_scan_dur: Optional[float] = None,
        session_id: Optional[str] = None
    ) -> List[tuple[float, float]]:
        """
        Scan video and return List of (timestamp, density_score).
        density_score is the number of alphanumeric characters found.
        """
        interval = interval if interval is not None else settings.ocr_interval
        max_scan_dur = max_scan_dur if max_scan_dur is not None else settings.ocr_max_scan_dur

        logger.info(f"Scanning for text density (interval: {interval}s, session: {session_id})...")
        ts_paths = self.extract_frames_batch(video_path, interval, max_duration=max_scan_dur, session_id=session_id)
        results: List[tuple[float, float]] = []

        workers = max(1, int(settings.ocr_parallel_threads))
        semaphore = asyncio.Semaphore(workers)

        async def _scan_one(ts: float, frame_path: Path):
            if ts > max_scan_dur:
                return ts, 0.0, "", frame_path
            async with semaphore:
                text = await self.detect_text(frame_path)
            density = float(len(''.join(c for c in text if c.isalnum())))
            return ts, density, text, frame_path

        tasks = [asyncio.create_task(_scan_one(ts, frame_path)) for ts, frame_path in ts_paths]
        for done in asyncio.as_completed(tasks):
            ts, density, text, frame_path = await done
            if ts <= max_scan_dur:
                results.append((ts, density))
                if density > 0:
                    self._maybe_save_debug_frame(frame_path, ts, text, f"density_{int(density)}")
            if frame_path.exists():
                # Robust deletion for Windows
                for _ in range(3):
                    try:
                        frame_path.unlink()
                        break
                    except PermissionError:
                        import gc
                        gc.collect()
                        await asyncio.sleep(0.1)
                    except Exception: break

        # Cleanup session dir if it was created and is empty
        if session_id:
            session_dir = self.data_dir / f"ocr_{session_id}"
            if session_dir.exists() and not list(session_dir.iterdir()):
                try:
                    session_dir.rmdir()
                except Exception: pass

        logger.info(f"Density scan completed for {len(results)} frames")
        return sorted(results, key=lambda x: x[0])

    def build_clean_segments_from_dirty(
        self,
        video_path: Path,
        density_results: List[tuple[float, float]],
        padding: Optional[float] = None,
        min_segment: Optional[float] = None,
        threshold: int = None
    ) -> List[tuple[float, float]]:
        """
        Build clean segments using a density threshold.
        """
        if threshold is None:
            threshold = int(settings.ocr_density_threshold)
        padding = padding if padding is not None else settings.ocr_padding
        min_segment = min_segment if min_segment is not None else settings.ocr_min_segment

        duration = get_video_duration(video_path)
        if duration <= 0:
            return []

        # Filter for "dirty" timestamps based on threshold
        dirty_ts = [ts for ts, density in density_results if density >= threshold]

        if not dirty_ts:
            return [(0.0, duration)]

        # Build dirty intervals with padding
        intervals: List[tuple[float, float]] = []
        for ts in dirty_ts:
            start = max(0.0, ts - padding)
            end = min(duration, ts + padding)
            if end > start:
                intervals.append((start, end))

        # Merge overlaps
        intervals.sort(key=lambda x: x[0])
        merged: List[tuple[float, float]] = []
        for s, e in intervals:
            if not merged or s > merged[-1][1]:
                merged.append((s, e))
            else:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))

        # Build clean segments as complement
        clean_segments: List[tuple[float, float]] = []
        prev = 0.0
        for s, e in merged:
            if s - prev >= min_segment:
                clean_segments.append((prev, s))
            prev = e
        if duration - prev >= min_segment:
            clean_segments.append((prev, duration))

        return clean_segments

    @staticmethod
    def loop_segments(
        segments: List[tuple[float, float]],
        target_duration: float,
        max_loops: int = 20
    ) -> List[tuple[float, float]]:
        """
        Loop segments in order until target duration is met, accounting for xfade overlap.
        """
        from config.settings import settings
        transition_dur = settings.video_transition_duration
        
        if not segments:
            return []

        out: List[tuple[float, float]] = []
        acc = 0.0
        loops = 0
        while acc < target_duration and loops < max_loops:
            for s, e in segments:
                out.append((s, e))
                segment_dur = e - s
                
                if len(out) == 1:
                    # First segment adds full duration
                    acc += segment_dur
                else:
                    # Subsequent segments add duration minus transition overlap
                    acc += (segment_dur - transition_dur)
                
                if acc >= target_duration:
                    break
            loops += 1

        return out
    
    async def detect_text(self, image_path: Path) -> str:
        """
        Detect text in image using local Tesseract OCR with multi-pass verification.
        This is intentionally strict to avoid burned-in text.
        """
        try:
            import subprocess
            import uuid
            loop = asyncio.get_running_loop()

            def _crop_and_resize(img: Image.Image) -> Image.Image:
                # Crop to final vertical aspect ratio (same as output video)
                target_ratio = settings.video_width / settings.video_height
                w, h = img.size
                current_ratio = w / h
                if current_ratio > target_ratio:
                    new_w = int(h * target_ratio)
                    left = (w - new_w) // 2
                    img = img.crop((left, 0, left + new_w, h))
                elif current_ratio < target_ratio:
                    new_h = int(w / target_ratio)
                    top = (h - new_h) // 2
                    img = img.crop((0, top, w, top + new_h))
                return img.resize((settings.video_width, settings.video_height), Image.Resampling.LANCZOS)

            def _build_variants() -> list[tuple[str, Image.Image, str]]:
                with Image.open(image_path) as img:
                    img = _crop_and_resize(img)
                    gray = ImageOps.grayscale(img)
                    pp = self._validated_preprocess_params()

                    # Enhanced preprocessing pipeline
                    # 1. Contrast enhancement (CLAHE-like effect)
                    enhanced = ImageEnhance.Contrast(gray).enhance(pp["contrast"])

                    # 2. Noise reduction (slight blur before sharpening)
                    denoised = enhanced.filter(ImageFilter.MedianFilter(size=3))

                    # 3. Sharpening for text clarity
                    sharp = denoised.filter(
                        ImageFilter.UnsharpMask(
                            radius=pp["unsharp_radius"],
                            percent=pp["unsharp_percent"],
                            threshold=pp["unsharp_threshold"],
                        )
                    )

                    # 4. High-contrast thresholding for bottom subtitle zone
                    w, h = sharp.size
                    bottom_zone = sharp.crop((0, int(h * float(settings.ocr_bottom_zone_start_ratio)), w, h))

                    # Adaptive thresholding for better text isolation
                    # Calculate optimal threshold based on image statistics
                    import numpy as np
                    bottom_array = np.array(bottom_zone)
                    optimal_threshold = int(np.median(bottom_array)) + int(settings.ocr_threshold_median_offset)
                    optimal_threshold = max(
                        int(settings.ocr_threshold_min),
                        min(int(settings.ocr_threshold_max), optimal_threshold),
                    )

                    # Convert to strict black & white
                    bin_bottom = bottom_zone.point(lambda p: 255 if p > optimal_threshold else 0)
                    bin_bottom = ImageOps.invert(bin_bottom)

                    variants = [
                        ("full_fast", sharp, str(settings.ocr_tesseract_psm_full)),
                        ("bottom_sub", bin_bottom, str(settings.ocr_tesseract_psm_bottom)),
                    ]
                    return variants

            variants = await loop.run_in_executor(None, _build_variants)

            async def run_tesseract_with_confidence(img: Image.Image, psm: str) -> tuple[str, float]:
                """
                Run Tesseract and return (text, avg_confidence)
                """
                tmp_path = None
                try:
                    tmp_name = f"ocr_{uuid.uuid4().hex}.png"
                    tmp_path = settings.data_dir / tmp_name
                    await loop.run_in_executor(None, lambda: img.save(tmp_path, format="PNG"))

                    # Language selection
                    if settings.ocr_use_multi_language:
                        lang = "eng+tur"  # English + Turkish
                    else:
                        lang = "eng"  # English only (default)

                    if settings.ocr_use_confidence_scoring:
                        # TSV output for confidence parsing
                        cmd = [
                            "tesseract",
                            str(tmp_path),
                            "stdout",
                            "-l", lang,
                            "--psm", psm,
                            "--oem", str(settings.ocr_tesseract_oem),
                            "-c", "tessedit_create_tsv=1"  # TSV output with confidence
                        ]
                    else:
                        # Standard text output (faster)
                        cmd = [
                            "tesseract",
                            str(tmp_path),
                            "stdout",
                            "-l", lang,
                            "--psm", psm,
                            "--oem", str(settings.ocr_tesseract_oem),
                        ]

                    result = await loop.run_in_executor(
                        None,
                        lambda: subprocess.run(cmd, capture_output=True, text=True, check=False, encoding="utf-8")
                    )

                    if not result or not result.stdout:
                        return "", 0.0

                    if settings.ocr_use_confidence_scoring:
                        # Parse TSV: level page_num block_num par_num line_num word_num left top width height conf text
                        text_parts = []
                        confidences = []

                        for line in result.stdout.strip().split('\n')[1:]:  # Skip header
                            parts = line.split('\t')
                            if len(parts) >= 12:
                                conf = parts[10]
                                word = parts[11]

                                try:
                                    conf_val = float(conf)
                                    if conf_val >= 0:
                                         # Valid confidence
                                        confidences.append(conf_val)
                                        if conf_val >= settings.ocr_confidence_threshold:
                                            text_parts.append(word)
                                except ValueError:
                                    continue

                        combined_text = ' '.join(text_parts)
                        avg_conf = sum(confidences) / len(confidences) if confidences else 0.0

                        return combined_text, avg_conf
                    else:
                        # No confidence filtering
                        return result.stdout.strip(), 100.0  # Assume perfect confidence

                finally:
                    if tmp_path and tmp_path.exists():
                        # Retry loop for Windows file locks
                        for _ in range(5):
                            try:
                                tmp_path.unlink()
                                break
                            except PermissionError:
                                await asyncio.sleep(0.2)
                            except Exception as e:
                                logger.warning(f"Unexpected error deleting OCR temp file: {e}")
                                break

            for name, img, psm in variants:
                text, confidence = await run_tesseract_with_confidence(img, psm)

                if text and confidence >= settings.ocr_confidence_threshold:
                    logger.debug(f"OCR Detected ({name}, conf={confidence:.1f}%): {text[:80]}...")
                    return text
                elif text and settings.ocr_use_confidence_scoring:
                    logger.debug(f"OCR Rejected ({name}, conf={confidence:.1f}% < {settings.ocr_confidence_threshold}): {text[:40]}")

            return ""
            
        except Exception as e:
            logger.error(f"Local OCR failed: {e}")
            return ""
    
    async def find_clean_segments(
        self,
        video_path: Path,
        audio_dur: float,
        interval: Optional[float] = None,
        max_scan_dur: Optional[float] = None,
        noise_threshold: int = None
    ) -> List[tuple[float, float]]:
        """
        Scan video and return list of clean (no text) segments.
        Uses adaptive interval if enabled (based on scene change rate).
        noise_threshold: Max alphanumeric characters allowed in a 'clean' frame.
        """
        # Use adaptive interval if feature flag enabled
        if interval is None:
            if settings.ocr_use_adaptive_interval:
                interval = self.calculate_adaptive_interval(video_path, audio_dur)
            else:
                interval = settings.ocr_interval

        max_scan_dur = max_scan_dur if max_scan_dur is not None else settings.ocr_max_scan_dur
        if noise_threshold is None:
            noise_threshold = int(settings.ocr_density_threshold)

        logger.info(f"Scanning entire video for clean segments (Precision: {interval}s, Threshold: {noise_threshold})...")
        
        # Scan up to the provided max duration (defaults to settings.ocr_max_scan_dur)
        scan_limit = max_scan_dur

        # Batch extract all frames at once (10x faster)
        ts_paths = self.extract_frames_batch(video_path, interval, max_duration=scan_limit)
        
        results = []
        workers = max(1, int(settings.ocr_parallel_threads))
        semaphore = asyncio.Semaphore(workers)

        async def _scan_clean(ts: float, frame_path: Path):
            if ts > scan_limit:
                return ts, False, "", frame_path, True
            if not frame_path.exists():
                return ts, False, "", frame_path, False
            async with semaphore:
                text = await self.detect_text(frame_path)
            clean_text = ''.join(c for c in text if c.isalnum())
            is_clean = len(clean_text) < noise_threshold
            return ts, is_clean, text, frame_path, False

        tasks = [asyncio.create_task(_scan_clean(ts, frame_path)) for ts, frame_path in ts_paths]
        for done in asyncio.as_completed(tasks):
            ts, is_clean, text, frame_path, skipped = await done
            if skipped:
                if frame_path.exists():
                    frame_path.unlink()
                continue
            if not frame_path.exists():
                logger.warning(f"Frame missing at {ts:.3f}s, treating as dirty")
                results.append({"ts": ts, "clean": False})
                continue

            if settings.ocr_keep_frames:
                frame_name = f"{'clean' if is_clean else 'dirty'}_{ts:.3f}.jpg"
                dest = settings.ocr_frames_dir / frame_name
                import shutil
                shutil.copy2(frame_path, dest)

            results.append({"ts": ts, "clean": is_clean})
            if not settings.ocr_keep_frames and frame_path.exists():
                # Robust deletion for Windows
                for _ in range(3):
                    try:
                        frame_path.unlink()
                        break
                    except PermissionError:
                        import gc
                        gc.collect()
                        await asyncio.sleep(0.1)
                    except Exception: break

        results.sort(key=lambda item: float(item["ts"]))

        # Apply temporal consistency filtering (reduce false positives)
        if settings.ocr_use_temporal_filtering:
            results = self._apply_temporal_filter(results, interval)

        # Group into segments
        segments = []
        start = None
        
        for i, res in enumerate(results):
            if res["clean"]:
                if start is None:
                    start = res["ts"]
            else:
                if start is not None:
                    end = res["ts"]
                    # Add segment if it's substantial (>0.5s)
                    if end - start >= float(settings.ocr_segment_min_duration_sec):
                        segments.append((start, end))
                    start = None
        
        # Handle last segment
        if start is not None:
            end = results[-1]["ts"]
            if end - start >= float(settings.ocr_segment_min_duration_sec):
                segments.append((start, end))
                
        # Final Verification: We need enough segments to cover audio_dur
        total_clean = sum(e - s for s, e in segments)
        logger.info(f"Zero-Text Scan Summary: Found {total_clean:.2f}s of text-free footage")
        
        if total_clean < audio_dur:
            logger.warning(f"Zero-Text Scan Summary: Clean footage ({total_clean:.2f}s) is shorter than audio ({audio_dur:.2f}s). Lower-level logic will handle reuse.")
        
        return segments
