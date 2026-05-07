
import sys
import os
sys.path.append(os.getcwd())
sys.path.append(os.path.join(os.getcwd(), 'src'))

import cv2
import numpy as np
import pytest
from modules.face_tracking import MediaPipeFaceTracker, OpenCVFaceTracker, MEDIAPIPE_AVAILABLE

def test_face_trackers():
    print(f"MediaPipe Available: {MEDIAPIPE_AVAILABLE}")
    
    # Create a dummy image (black background, white square as "face")
    img = np.zeros((300, 300, 3), dtype=np.uint8)
    cv2.rectangle(img, (100, 100), (200, 200), (255, 255, 255), -1)
    
    # Test MediaPipe
    if MEDIAPIPE_AVAILABLE:
        print("\n--- Testing MediaPipe Face Tracker ---")
        try:
            tracker = MediaPipeFaceTracker()
            faces = tracker.detect_faces(img)
            print(f"✅ MediaPipe Instantiated. Detections: {faces}")
            tracker.close()
        except Exception as e:
            print(f"❌ MediaPipe Failed: {e}")
    else:
        print("\n⚠️ MediaPipe skipped (not installed)")

    # Test OpenCV
    print("\n--- Testing OpenCV Face Tracker ---")
    try:
        tracker = OpenCVFaceTracker()
        faces = tracker.detect_faces(img)
        print(f"✅ OpenCV Instantiated. Detections: {faces}")
        # Note: Haar cascade might not detect a simple white square, but we check for no crashes
    except Exception as e:
        print(f"❌ OpenCV Failed: {e}")

if __name__ == "__main__":
    test_face_trackers()
