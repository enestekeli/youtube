"""
Profile Smart-crop and OCR hotspots, and tune worker counts.
"""

from __future__ import annotations

import argparse
import asyncio
import cProfile
import json
import pstats
import sys
from datetime import datetime
from pathlib import Path
from time import perf_counter

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from config.settings import settings  # noqa: E402
from modules.ocr import OCRProcessor  # noqa: E402
from modules.smart_crop import smart_cropper  # noqa: E402
from utils.ffmpeg_wrapper import get_video_duration  # noqa: E402


def _profile_smart_crop(video_path: Path, seconds: float, width: int, height: int, output_dir: Path) -> dict:
    dur = min(float(seconds), float(get_video_duration(video_path)))
    profiler = cProfile.Profile()
    start = perf_counter()
    profiler.enable()
    expr = smart_cropper.get_dynamic_crop_expr(video_path, 0.0, dur, width, height)
    profiler.disable()
    elapsed = perf_counter() - start

    stats_path = output_dir / "smart_crop.prof"
    profiler.dump_stats(str(stats_path))

    top = pstats.Stats(profiler).sort_stats("cumtime")
    top_text_path = output_dir / "smart_crop_top.txt"
    with top_text_path.open("w", encoding="utf-8") as f:
        top.stream = f
        top.print_stats(25)

    return {
        "elapsed_sec": round(elapsed, 3),
        "duration_profiled_sec": round(dur, 3),
        "expr_len": len(expr),
        "stats_file": str(stats_path),
        "top_file": str(top_text_path),
    }


async def _profile_ocr(video_path: Path, seconds: float, output_dir: Path) -> dict:
    ocr = OCRProcessor()
    dur = min(float(seconds), float(get_video_duration(video_path)))
    start = perf_counter()
    density = await ocr.scan_text_timestamps(video_path, interval=float(settings.ocr_interval), max_scan_dur=dur)
    elapsed = perf_counter() - start

    return {
        "elapsed_sec": round(elapsed, 3),
        "duration_profiled_sec": round(dur, 3),
        "frames_scanned": len(density),
    }


async def _tune_ocr_workers(video_path: Path, seconds: float, candidates: list[int]) -> dict:
    original = int(settings.ocr_parallel_threads)
    results = []
    for workers in candidates:
        settings.ocr_parallel_threads = int(workers)
        ocr = OCRProcessor()
        start = perf_counter()
        await ocr.scan_text_timestamps(video_path, interval=float(settings.ocr_interval), max_scan_dur=seconds)
        elapsed = perf_counter() - start
        results.append({"workers": int(workers), "elapsed_sec": round(elapsed, 3)})
    settings.ocr_parallel_threads = original
    best = min(results, key=lambda x: x["elapsed_sec"]) if results else {"workers": original}
    return {"candidates": results, "best_workers": int(best["workers"])}


def _tune_smart_crop_workers(video_path: Path, seconds: float, width: int, height: int, candidates: list[int]) -> dict:
    original_workers = int(settings.smart_crop_workers)
    original_parallel = bool(settings.smart_crop_parallel_enabled)
    results = []
    for workers in candidates:
        settings.smart_crop_parallel_enabled = True
        settings.smart_crop_workers = int(workers)
        smart_cropper.parallel_enabled = True
        smart_cropper.parallel_workers = int(workers)
        start = perf_counter()
        smart_cropper.get_dynamic_crop_expr(video_path, 0.0, seconds, width, height)
        elapsed = perf_counter() - start
        results.append({"workers": int(workers), "elapsed_sec": round(elapsed, 3)})
    settings.smart_crop_workers = original_workers
    settings.smart_crop_parallel_enabled = original_parallel
    smart_cropper.parallel_workers = original_workers
    smart_cropper.parallel_enabled = original_parallel
    best = min(results, key=lambda x: x["elapsed_sec"]) if results else {"workers": original_workers}
    return {"candidates": results, "best_workers": int(best["workers"])}


def main() -> int:
    parser = argparse.ArgumentParser(description="Profile Smart-crop and OCR hotspots.")
    parser.add_argument("--video", required=True)
    parser.add_argument("--seconds", type=float, default=20.0)
    parser.add_argument("--width", type=int, default=1080)
    parser.add_argument("--height", type=int, default=1920)
    parser.add_argument("--worker-candidates", default="2,4,6,8")
    parser.add_argument("--output-dir", default="artifacts/profiling")
    args = parser.parse_args()

    video_path = Path(args.video)
    output_dir = Path(args.output_dir) / datetime.now().strftime("%Y%m%d_%H%M%S")
    output_dir.mkdir(parents=True, exist_ok=True)

    candidates = [max(1, int(v.strip())) for v in args.worker_candidates.split(",") if v.strip()]
    seconds = float(args.seconds)

    smart_profile = _profile_smart_crop(video_path, seconds, int(args.width), int(args.height), output_dir)
    ocr_profile = asyncio.run(_profile_ocr(video_path, seconds, output_dir))
    smart_tune = _tune_smart_crop_workers(video_path, seconds, int(args.width), int(args.height), candidates)
    ocr_tune = asyncio.run(_tune_ocr_workers(video_path, seconds, candidates))

    report = {
        "video": str(video_path),
        "seconds_profiled": seconds,
        "smart_crop_profile": smart_profile,
        "ocr_profile": ocr_profile,
        "smart_crop_worker_tuning": smart_tune,
        "ocr_worker_tuning": ocr_tune,
        "recommendations": {
            "smart_crop_workers": smart_tune["best_workers"],
            "ocr_parallel_threads": ocr_tune["best_workers"],
        },
    }
    report_path = output_dir / "hotspot_profile_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8", newline="")
    print(f"Hotspot profile report: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
