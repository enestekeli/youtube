"""
Profiling trend gate and regression detector.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any


METRIC_PATHS = {
    "smart_crop_elapsed_sec": ("smart_crop_profile", "elapsed_sec"),
    "ocr_elapsed_sec": ("ocr_profile", "elapsed_sec"),
}


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8", newline="")


def _pick_metric(report: dict[str, Any], metric_name: str) -> float:
    section, field = METRIC_PATHS[metric_name]
    value = float(report.get(section, {}).get(field, 0.0))
    return max(0.0, value)


def load_history(path: Path) -> list[dict[str, Any]]:
    payload = _read_json(path, [])
    if isinstance(payload, list):
        return payload
    return []


def evaluate_regression(
    current_metrics: dict[str, float],
    history: list[dict[str, Any]],
    *,
    max_regression_percent: float,
    absolute_tolerance_sec: float,
    window_size: int,
    min_samples: int,
) -> tuple[bool, dict[str, Any]]:
    details: dict[str, Any] = {
        "checks": {},
        "regression_detected": False,
        "reason": "",
    }
    if len(history) < min_samples:
        details["reason"] = (
            f"insufficient baseline samples ({len(history)}/{min_samples}); gate skipped"
        )
        return True, details

    recent = history[-window_size:] if window_size > 0 else history
    regression_found = False
    for metric_name, current in current_metrics.items():
        baseline_values = []
        for entry in recent:
            metrics = entry.get("metrics", {})
            if metric_name in metrics:
                baseline_values.append(float(metrics[metric_name]))
        if not baseline_values:
            details["checks"][metric_name] = {
                "status": "skipped",
                "message": "no baseline values",
            }
            continue

        baseline = float(median(baseline_values))
        allowed = baseline * (1.0 + (max_regression_percent / 100.0)) + absolute_tolerance_sec
        reg_pct = ((current - baseline) / baseline * 100.0) if baseline > 0 else 0.0
        status = "pass" if current <= allowed else "fail"
        if status == "fail":
            regression_found = True

        details["checks"][metric_name] = {
            "status": status,
            "baseline_sec": round(baseline, 3),
            "current_sec": round(current, 3),
            "allowed_sec": round(allowed, 3),
            "regression_percent": round(reg_pct, 2),
            "window_samples": len(baseline_values),
        }

    details["regression_detected"] = regression_found
    details["reason"] = "regression detected" if regression_found else "within threshold"
    return (not regression_found), details


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate profiling trend and fail on regressions.")
    parser.add_argument("--report-file", required=True)
    parser.add_argument("--history-file", default="artifacts/profiling_history.json")
    parser.add_argument("--summary-file", default="artifacts/profiling_summary.json")
    parser.add_argument("--max-regression-percent", type=float, default=20.0)
    parser.add_argument("--absolute-tolerance-sec", type=float, default=0.75)
    parser.add_argument("--window-size", type=int, default=5)
    parser.add_argument("--min-samples", type=int, default=3)
    parser.add_argument("--branch", default="")
    parser.add_argument("--commit", default="")
    parser.add_argument("--run-id", default="")
    args = parser.parse_args()

    report_file = Path(args.report_file)
    history_file = Path(args.history_file)
    summary_file = Path(args.summary_file)

    report = _read_json(report_file, {})
    if not isinstance(report, dict) or not report:
        raise ValueError(f"Invalid report file: {report_file}")

    current_metrics = {name: _pick_metric(report, name) for name in METRIC_PATHS}
    history = load_history(history_file)

    passed, eval_details = evaluate_regression(
        current_metrics,
        history,
        max_regression_percent=float(args.max_regression_percent),
        absolute_tolerance_sec=float(args.absolute_tolerance_sec),
        window_size=int(args.window_size),
        min_samples=int(args.min_samples),
    )

    entry = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "branch": args.branch,
        "commit": args.commit,
        "run_id": args.run_id,
        "report_file": str(report_file),
        "metrics": current_metrics,
        "result": "pass" if passed else "fail",
    }
    history.append(entry)
    history = history[-100:]
    _write_json(history_file, history)

    summary = {
        "current": entry,
        "history_size": len(history),
        "policy": {
            "max_regression_percent": float(args.max_regression_percent),
            "absolute_tolerance_sec": float(args.absolute_tolerance_sec),
            "window_size": int(args.window_size),
            "min_samples": int(args.min_samples),
        },
        "evaluation": eval_details,
    }
    _write_json(summary_file, summary)

    print(
        "Profiling gate => "
        f"smart_crop={current_metrics['smart_crop_elapsed_sec']:.3f}s "
        f"ocr={current_metrics['ocr_elapsed_sec']:.3f}s "
        f"result={'PASS' if passed else 'FAIL'}"
    )
    print(f"Evaluation: {eval_details['reason']}")
    return 0 if passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
