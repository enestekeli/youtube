"""MediaPipe smoke check.

Pytest-safe: no sys.exit at import time.
Run manually with: python test_mediapipe.py
"""

from __future__ import annotations


def check_mediapipe() -> tuple[bool, str]:
    try:
        import mediapipe as mp
    except ImportError as e:
        return False, f"MediaPipe not installed: {e}"

    try:
        try:
            mp_face = mp.solutions.face_detection
            source = "mp.solutions.face_detection"
        except AttributeError:
            import mediapipe.python.solutions.face_detection as mp_face
            source = "mediapipe.python.solutions.face_detection"

        detector = mp_face.FaceDetection(min_detection_confidence=0.5)
        detector.close()
        return True, f"MediaPipe face detection ok ({source})"
    except Exception as e:
        return False, f"MediaPipe face detection init failed: {e}"


def test_mediapipe_smoke():
    """Optional dependency smoke test. Skips when mediapipe is unavailable."""
    try:
        import pytest
    except Exception:
        pytest = None

    ok, msg = check_mediapipe()
    if not ok and pytest is not None and "not installed" in msg.lower():
        pytest.skip(msg)
    assert ok, msg


if __name__ == "__main__":
    ok, msg = check_mediapipe()
    symbol = "OK" if ok else "FAIL"
    print(f"[{symbol}] {msg}")
    raise SystemExit(0 if ok else 1)
