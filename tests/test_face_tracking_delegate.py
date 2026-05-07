import pytest

from modules.face_tracking import MEDIAPIPE_AVAILABLE, MediaPipeFaceTracker, settings


@pytest.mark.skipif(not MEDIAPIPE_AVAILABLE, reason="MediaPipe unavailable")
def test_face_tracking_uses_cpu_delegate_by_default():
    settings.face_tracking_use_gpu = False
    delegate = MediaPipeFaceTracker._get_delegate()
    assert delegate == MediaPipeFaceTracker._get_delegate.__globals__["python"].BaseOptions.Delegate.CPU
