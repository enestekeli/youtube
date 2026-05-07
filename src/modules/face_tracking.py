"""
Face Tracking Abstraction Layer
Supports MediaPipe (Primary) and OpenCV Haar Cascade (Legacy Fallback)
"""

import abc
import base64
import hashlib
import os
from pathlib import Path
from typing import List, Tuple, Optional
import cv2
import numpy as np
from loguru import logger
import requests # For model download

from config.settings import settings

# Suppress TensorFlow Lite verbose warnings (inference_feedback_manager is informational only)
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

try:
    import mediapipe as mp
    from mediapipe.tasks import python
    from mediapipe.tasks.python import vision
    MEDIAPIPE_AVAILABLE = True
except ImportError as e:
    MEDIAPIPE_AVAILABLE = False
    logger.warning(f"MediaPipe not installed or sub-dependency missing: {e}. Smart Crop will degrade to OpenCV Haar Cascades.")
except Exception as e:
    MEDIAPIPE_AVAILABLE = False
    logger.error(f"MediaPipe failed to load: {e}. Smart Crop will degrade to OpenCV Haar Cascades.")

class FaceTracker(abc.ABC):
    """Abstract base class for face detection strategies"""
    
    @abc.abstractmethod
    def detect_faces(self, frame: np.ndarray) -> List[Tuple[int, int, int, int]]:
        """
        Detect faces in a frame.
        returns: List of (x, y, w, h) bounding boxes
        """
        pass

    @abc.abstractmethod
    def close(self):
        """Release resources"""
        pass


class MediaPipeFaceTracker(FaceTracker):
    """
    Modern AI-based face detection using Google MediaPipe Tasks API.
    """
    MODEL_URL = "https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/1/blaze_face_short_range.tflite"
    MODEL_FILENAME = "blaze_face_short_range.tflite"
    MIN_MODEL_BYTES = 1024

    @staticmethod
    def _get_delegate():
        """Face tracking can be kept on CPU while the rest of the pipeline uses GPU."""
        return (
            python.BaseOptions.Delegate.GPU
            if getattr(settings, "face_tracking_use_gpu", False)
            else python.BaseOptions.Delegate.CPU
        )

    def __init__(self, model_selection: int = 1, min_detection_confidence: float = 0.5):
        if not MEDIAPIPE_AVAILABLE:
            raise RuntimeError("MediaPipe is not available")
            
        self.model_path = Path("assets/models") / self.MODEL_FILENAME
        self._ensure_model_exists()
        
        try:
            delegate = self._get_delegate()
            base_options = python.BaseOptions(
                model_asset_path=str(self.model_path),
                delegate=delegate,
            )
            options = vision.FaceDetectorOptions(base_options=base_options, min_detection_confidence=min_detection_confidence)
            self.detector = vision.FaceDetector.create_from_options(options)
            logger.info(
                f"Initialized MediaPipe FaceTracker (Tasks API, Delegate: {'GPU' if delegate == python.BaseOptions.Delegate.GPU else 'CPU'})"
            )
        except Exception as e:
            logger.error(f"Failed to initialize MediaPipe FaceDetector: {e}")
            raise

    def _ensure_model_exists(self):
        if self._is_model_file_valid(self.model_path):
            return

        if self.model_path.exists():
            logger.warning(f"Existing MediaPipe model is invalid, re-downloading: {self.model_path}")
            try:
                self.model_path.unlink()
            except Exception:
                pass

        logger.info(f"Downloading MediaPipe Face Detection model to {self.model_path}...")
        self.model_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.model_path.with_suffix(self.model_path.suffix + ".part")

        try:
            with requests.get(self.MODEL_URL, timeout=30, stream=True) as response:
                response.raise_for_status()
                expected_md5 = self._extract_md5_header(response.headers.get("x-goog-hash", ""))
                md5_hasher = hashlib.md5()

                with open(temp_path, "wb") as f:
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        if not chunk:
                            continue
                        f.write(chunk)
                        md5_hasher.update(chunk)

                if expected_md5:
                    actual_md5 = base64.b64encode(md5_hasher.digest()).decode("ascii")
                    if actual_md5 != expected_md5:
                        raise RuntimeError("Downloaded model checksum mismatch (md5)")

            if not self._is_model_file_valid(temp_path):
                raise RuntimeError("Downloaded model file is incomplete or invalid")

            temp_path.replace(self.model_path)
            logger.success("Model downloaded successfully.")
        except Exception as e:
            try:
                if temp_path.exists():
                    temp_path.unlink()
            except Exception:
                pass
            logger.error(f"Failed to download model: {e}")
            raise RuntimeError("Could not download MediaPipe model")

    @classmethod
    def _is_model_file_valid(cls, path: Path) -> bool:
        """Basic integrity checks for a downloaded TFLite model file."""
        if not path.exists() or path.stat().st_size < cls.MIN_MODEL_BYTES:
            return False
        try:
            with open(path, "rb") as f:
                header = f.read(8)
            # FlatBuffer file identifier for TFLite is "TFL3" at bytes [4:8].
            return len(header) >= 8 and header[4:8] == b"TFL3"
        except Exception:
            return False

    @staticmethod
    def _extract_md5_header(x_goog_hash: str) -> Optional[str]:
        """
        Parse x-goog-hash header and return md5 value when available.
        Example: 'crc32c=....,md5=....'
        """
        if not x_goog_hash:
            return None
        for part in x_goog_hash.split(","):
            token = part.strip()
            if token.startswith("md5="):
                return token.split("=", 1)[1].strip() or None
        return None

    def detect_faces(self, frame: np.ndarray) -> List[Tuple[int, int, int, int]]:
        # MediaPipe Tasks requires MP Image
        rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
        
        detection_result = self.detector.detect(mp_image)
        
        faces = []
        if detection_result.detections:
            h, w, _ = frame.shape
            for detection in detection_result.detections:
                bbox = detection.bounding_box
                # bbox has origin_x, origin_y, width, height
                x = bbox.origin_x
                y = bbox.origin_y
                bw = bbox.width
                bh = bbox.height
                
                # Sanity check bounds
                x = max(0, x)
                y = max(0, y)
                bw = min(w - x, bw)
                bh = min(h - y, bh)
                
                faces.append((x, y, bw, bh))
        
        return faces

    def close(self):
        if self.detector:
            self.detector.close()


class OpenCVFaceTracker(FaceTracker):
    """
    Legacy Haar Cascade detector.
    Fallback for when MediaPipe is unavailable.
    """
    def __init__(self, scale_factor: float = 1.1, min_neighbors: int = 5):
        self.scale_factor = scale_factor
        self.min_neighbors = min_neighbors
        
        # Load pre-trained Haar cascade
        cascade_path = cv2.data.haarcascades + 'haarcascade_frontalface_default.xml'
        self.face_cascade = cv2.CascadeClassifier(cascade_path)
        if self.face_cascade.empty():
            logger.error("Failed to load Haar Cascade XML")

    def detect_faces(self, frame: np.ndarray) -> List[Tuple[int, int, int, int]]:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = self.face_cascade.detectMultiScale(
            gray,
            scaleFactor=self.scale_factor,
            minNeighbors=self.min_neighbors,
            minSize=(30, 30)
        )
        # Convert numpy int32 to python int
        return [(int(x), int(y), int(w), int(h)) for (x, y, w, h) in faces]

    def close(self):
        pass
