"""
Smart cropping module for video processing
"""

from typing import List, Tuple, Optional, Dict
from pathlib import Path
import cv2
import numpy as np
from loguru import logger
import math
import os
import concurrent.futures
from concurrent.futures import ProcessPoolExecutor
import multiprocessing

# Suppress TensorFlow Lite inference_feedback_manager warnings (benign, noisy)
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

from config.settings import settings
from modules.face_tracking import MediaPipeFaceTracker, OpenCVFaceTracker, MEDIAPIPE_AVAILABLE


def _detect_faces_worker(
    frame_path: Path, 
    scale_factor: float, 
    min_neighbors: int,
    use_mediapipe: bool = True
) -> List[Tuple[int, int, int, int]]:
    """
    Worker function for parallel face detection.
    Must be top-level for pickling.
    """
    try:
        if not frame_path.exists():
            return []
            
        img = cv2.imread(str(frame_path))
        if img is None:
            return []

        # Choose tracker based on flag (ProcessPool needs new instance per worker)
        if use_mediapipe and MEDIAPIPE_AVAILABLE:
            tracker = None
            try:
                tracker = MediaPipeFaceTracker()
                faces = tracker.detect_faces(img)
            except Exception:
                # Fallback in worker if MP fails
                tracker = OpenCVFaceTracker(scale_factor=scale_factor, min_neighbors=min_neighbors)
                faces = tracker.detect_faces(img)
            finally:
                if tracker:
                    tracker.close()
        else:
            # Fallback to OpenCV HAAR
            tracker = OpenCVFaceTracker(scale_factor=scale_factor, min_neighbors=min_neighbors)
            faces = tracker.detect_faces(img)
            # No close needed for OpenCV tracker
            
        return faces
        
    except Exception as e:
        logger.error(f"Face detection worker failed: {e}")
        return []


def _detect_faces_worker_wrapper(args):
    """Wrapper to unpack args for map"""
    return _detect_faces_worker(*args)


class SmartCropper:
    def __init__(self):
        # Configure tracker preference
        self.use_mediapipe = MEDIAPIPE_AVAILABLE
        if self.use_mediapipe:
            logger.info("Using AI Face Tracking (MediaPipe)")
        else:
            logger.warning("Using Legacy Face Tracking (Haar Cascade) - Install mediapipe for better results")

        self.scale_factor = settings.smart_crop_detect_scale_factor
        self.min_neighbors = settings.smart_crop_detect_min_neighbors
        self.sample_step = settings.smart_crop_sample_step
        self._expr_cache = {}
        self._mp_tracker: Optional[MediaPipeFaceTracker] = None

    def _get_mp_tracker(self) -> MediaPipeFaceTracker:
        if self._mp_tracker is None:
            self._mp_tracker = MediaPipeFaceTracker()
        return self._mp_tracker

    def _detect_faces(self, img: np.ndarray) -> List[Tuple[int, int, int, int]]:
        """
        Detect faces in a frame using the configured strategy (Main Thread)
        """
        if self.use_mediapipe:
            try:
                tracker = self._get_mp_tracker()
                faces = tracker.detect_faces(img)
            except Exception as e:
                logger.warning(f"MediaPipe failed in main thread, falling back to OpenCV: {e}")
                tracker = OpenCVFaceTracker(scale_factor=self.scale_factor, min_neighbors=self.min_neighbors)
                faces = tracker.detect_faces(img)
        else:
            tracker = OpenCVFaceTracker(scale_factor=self.scale_factor, min_neighbors=self.min_neighbors)
            faces = tracker.detect_faces(img)
            
        return faces

    def get_dynamic_crop_expr(
        self,
        video_path: Path,
        start_time: float,
        end_time: float,
        target_w: int,
        target_h: int,
    ) -> str:
        """
        Generate FFmpeg crop expression for dynamic face tracking.
        """
        cache_key = (str(video_path), start_time, end_time, target_w, target_h)
        if cache_key in self._expr_cache:
            return self._expr_cache[cache_key]

        # 1. Extract frames
        from utils.ffmpeg_wrapper import extract_frames_range
        fps = settings.smart_crop_fps_fallback
        
        frame_dir = settings.data_dir / "smart_crop_frames"
        frame_dir.mkdir(exist_ok=True)
        
        # We only need keyframes for tracking points
        extract_fps = 10.0
        duration = end_time - start_time
        
        frames = extract_frames_range(
            video_path, 
            start_time, 
            end_time, 
            extract_fps, 
            output_dir=frame_dir
        )
        
        if not frames:
            logger.warning(f"SmartCrop: No frames extracted for {video_path.name}")
            return f"(iw-{target_w})/2"

        # Get video dimensions from first frame
        first_img = cv2.imread(str(frames[0]))
        if first_img is None:
             return f"(iw-{target_w})/2"
             
        img_height, img_width = first_img.shape[:2]
        
        # 2. Detect faces
        detections = [] # List of (timestamp, center_x)
        
        # Parallel detection
        if settings.smart_crop_parallel_enabled:
            # Prepare arguments for each frame
            ts_start = 0.0
            dt = 1.0 / extract_fps
            
            task_args = []
            for i, fpath in enumerate(frames):
                # Skip frames based on sample step to save CPU
                if i % self.sample_step != 0:
                    continue
                task_args.append((fpath, self.scale_factor, self.min_neighbors, self.use_mediapipe))
                
            with ProcessPoolExecutor(max_workers=settings.smart_crop_workers) as executor:
                results = list(executor.map(_detect_faces_worker_wrapper, task_args))
                
            # Map results back to timestamps
            for i, faces in enumerate(results):
                # We need to map back to the original index to calculate timestamp correctly
                # Since we skipped frames, we need to reconstruct the index
                # (Assuming results come back in order from map)
                original_idx = i * self.sample_step
                ts = original_idx * dt
                
                cx = -1
                if faces:
                    # Pick largest face
                    chosen = max(faces, key=lambda r: r[2] * r[3])
                    x, y, w, h = chosen
                    cx = x + w / 2
                    
                detections.append((ts, cx))
        else:
            # Serial detection
            dt = 1.0 / extract_fps
            for i, fpath in enumerate(frames):
                if i % self.sample_step != 0:
                    continue
                
                ts = i * dt
                img = cv2.imread(str(fpath))
                if img is None: 
                    continue
                    
                faces = self._detect_faces(img)
                cx = -1
                if faces:
                    chosen = max(faces, key=lambda r: r[2] * r[3])
                    x, y, w, h = chosen
                    cx = x + w / 2
                
                detections.append((ts, cx))
                
        # cleanup frames
        for f in frames:
            try:
                f.unlink()
            except Exception:
                pass

        # 3. Smooth and Generate Expression using EMA
        scale_factor = float(target_h) / float(img_height)
        scaled_width = int(round((img_width * scale_factor) / 2.0) * 2)
        scaled_width = max(2, scaled_width)
        max_crop_x = max(0.0, float(scaled_width - target_w))
        
        # Helper to convert raw center_x to cropped top-left X
        def get_clamped_x(center_x: float) -> float:
            if center_x < 0: return (scaled_width - target_w) / 2.0 # Default center
            
            center_x_scaled = center_x * scale_factor
            raw_x = center_x_scaled - (target_w / 2.0)
            return max(0.0, min(max_crop_x, raw_x))

        # Apply smoothing
        smoothed_points = []
        last_x = get_clamped_x(-1) # Start at center
        
        # alpha smoothing factor
        alpha = settings.smart_crop_smooth_alpha
        if duration > settings.smart_crop_long_segment_secs:
            alpha = settings.smart_crop_long_alpha
            
        dt = 1.0 / extract_fps

        for ts, cx in detections:
            target_x = get_clamped_x(cx)
            
            # If face lost (cx = -1), logic depends on settings
            if cx < 0:
                if settings.smart_crop_use_center_return_after_face:
                     target_x = (scaled_width - target_w) / 2.0
                else:
                     # target_x = last_x # Hold last position behavior
                     pass # Don't update target_x, essentially hold last_x target? 
                     # Wait, EMA logic uses target_x. If we want to hold, we should set target_x = last_x (the smoothed value)
                     target_x = last_x
            
            # EMA Smoothing
            new_x = last_x + alpha * (target_x - last_x)
            
            # Speed limit
            max_speed = settings.smart_crop_base_pan_speed * dt
            delta = new_x - last_x
            if abs(delta) > max_speed:
                new_x = last_x + math.copysign(max_speed, delta)
                
            smoothed_points.append((ts, new_x))
            last_x = new_x

        # 4. Compact points to reduce FFmpeg expression length
        if not smoothed_points:
            return f"(iw-{target_w})/2"
            
        compact = [smoothed_points[0]]
        for i in range(1, len(smoothed_points)):
            prev_t, prev_x = compact[-1]
            curr_t, curr_x = smoothed_points[i]
            
            # Simple decimation: if value changed little, skip
            if abs(curr_x - prev_x) > 1.0:
                compact.append((curr_t, curr_x))
        
        # Ensure last point included
        if compact[-1] != smoothed_points[-1]:
            compact.append(smoothed_points[-1])
            
        # 5. Build FFmpeg expression (Nested IF structure)
        # Why Nested IF? 
        # - between(t, a, b) is inclusive, leading to overlaps and SUMMING of values.
        # - Epsilon gaps (e.g. 0.299 to 0.300) lead to values dropping to 0 (flicker).
        # - Nested IF ensures exactly ONE branch is taken for any T, with NO gaps.
        
        # Build pieces for interpolation at each segment
        # part = (condition, value_expr)
        segments_data = []
        for i in range(len(compact) - 1):
            t1, x1 = compact[i]
            t2, x2 = compact[i + 1]
            dt_seg = max(1e-6, t2 - t1)
            # lerp: x1 + (x2 - x1) * (t - t1) / dt_seg
            val_expr = f"({x1:.1f}+({x2 - x1:.1f})*(t-{t1:.3f})/{dt_seg:.3f})"
            segments_data.append((t2, val_expr))

        # Build the nested IF string from end to beginning
        # if(t < t2, val2, if(t < t3, val3, default))
        first_t, first_x = compact[0]
        final_x = compact[-1][1]
        
        # Start with the deepest "else" (the value for after the last tracked point)
        current_expr = f"{final_x:.1f}"
        
        # Nest backwards: if(t < t_i, val_i, current_expr)
        for t_end, val_expr in reversed(segments_data):
            current_expr = f"if(lt(t,{t_end:.3f}),{val_expr},{current_expr})"
            
        # Handle pre-roll: if t < first_t, then first_x
        if first_t > 0:
            current_expr = f"if(lt(t,{first_t:.3f}),{first_x:.1f},{current_expr})"
            
        dynamic_expr = current_expr
        
        # Wrap in a safe default (though nested if should cover all)
        final_expr = dynamic_expr
        
        self._expr_cache[cache_key] = final_expr
        return final_expr

    def get_crop_center(self, video_path: Path, start_time: float, end_time: float) -> float:
        """Legacy support - returns median center (static)."""
        return 0.5

    def close(self):
        if self._mp_tracker is not None:
            try:
                self._mp_tracker.close()
            except Exception:
                pass
            self._mp_tracker = None


# Global instance for easy access
smart_cropper = SmartCropper()
