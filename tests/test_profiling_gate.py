from tools.profiling_gate import evaluate_regression


def test_gate_skips_when_history_insufficient():
    passed, details = evaluate_regression(
        {"smart_crop_elapsed_sec": 1.0, "ocr_elapsed_sec": 2.0},
        [],
        max_regression_percent=20.0,
        absolute_tolerance_sec=0.5,
        window_size=5,
        min_samples=3,
    )
    assert passed is True
    assert "insufficient baseline" in details["reason"]


def test_gate_fails_on_regression():
    history = [
        {"metrics": {"smart_crop_elapsed_sec": 1.0, "ocr_elapsed_sec": 2.0}},
        {"metrics": {"smart_crop_elapsed_sec": 1.1, "ocr_elapsed_sec": 2.1}},
        {"metrics": {"smart_crop_elapsed_sec": 1.0, "ocr_elapsed_sec": 2.0}},
    ]
    passed, details = evaluate_regression(
        {"smart_crop_elapsed_sec": 2.0, "ocr_elapsed_sec": 2.2},
        history,
        max_regression_percent=20.0,
        absolute_tolerance_sec=0.1,
        window_size=5,
        min_samples=3,
    )
    assert passed is False
    assert details["regression_detected"] is True
    assert details["checks"]["smart_crop_elapsed_sec"]["status"] == "fail"


def test_gate_passes_when_within_threshold():
    history = [
        {"metrics": {"smart_crop_elapsed_sec": 1.0, "ocr_elapsed_sec": 2.0}},
        {"metrics": {"smart_crop_elapsed_sec": 1.1, "ocr_elapsed_sec": 2.1}},
        {"metrics": {"smart_crop_elapsed_sec": 0.9, "ocr_elapsed_sec": 1.9}},
    ]
    passed, details = evaluate_regression(
        {"smart_crop_elapsed_sec": 1.25, "ocr_elapsed_sec": 2.3},
        history,
        max_regression_percent=20.0,
        absolute_tolerance_sec=0.2,
        window_size=3,
        min_samples=3,
    )
    assert passed is True
    assert details["regression_detected"] is False
