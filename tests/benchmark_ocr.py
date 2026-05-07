"""
OCR System Benchmark Suite

Tests OCR accuracy and performance across different video types.
Generates detailed reports with precision/recall/F1 metrics.

Usage:
    python tests/benchmark_ocr.py --test-dir data/ocr_test_clips/
    python tests/benchmark_ocr.py --video data/ocr_test_clips/clean/dialog_01.mp4
"""

import asyncio
import json
import time
from pathlib import Path
from typing import Dict
from datetime import datetime
import argparse

from loguru import logger

# Add parent directory to path
import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.modules.ocr import OCRProcessor
from utils.ffmpeg_wrapper import get_video_duration


async def benchmark_single_video(
    ocr: OCRProcessor,
    video_path: Path,
    ground_truth: Dict
) -> Dict:
    """
    Benchmark OCR on a single video with ground truth annotations

    Args:
        ocr: OCR processor instance
        video_path: Path to video file
        ground_truth: {
            "has_text": bool,
            "text_timestamps": [0.5, 12.3, ...],  # Timestamps where text appears
            "description": str
        }

    Returns:
        Benchmark results dict
    """
    logger.info(f"\n{'='*60}")
    logger.info(f"Benchmarking: {video_path.name}")
    logger.info(f"{'='*60}")

    duration = get_video_duration(video_path)
    audio_dur = min(duration, 60.0)  # Test first 60s

    # Measure processing time
    start_time = time.time()

    # Run OCR scan
    try:
        clean_segments = await ocr.find_clean_segments(
            video_path=video_path,
            audio_dur=audio_dur,
            noise_threshold=4
        )
        processing_time = time.time() - start_time

        # Calculate metrics
        # Detected text timestamps are gaps between clean segments
        detected_text_timestamps = []

        # Convert clean segments to dirty timestamps
        prev_end = 0.0
        for start, end in clean_segments:
            if start > prev_end:
                # Gap = text detected
                detected_text_timestamps.append((prev_end + start) / 2)  # Mid-point
            prev_end = end

        # Ground truth text timestamps
        gt_timestamps = ground_truth.get("text_timestamps", [])

        # Calculate True Positives (within ±0.5s tolerance)
        tolerance = 0.5
        true_positives = 0
        for gt_ts in gt_timestamps:
            for det_ts in detected_text_timestamps:
                if abs(det_ts - gt_ts) <= tolerance:
                    true_positives += 1
                    break

        # False Negatives: Missed ground truth timestamps
        false_negatives = len(gt_timestamps) - true_positives

        # False Positives: Detected timestamps not in ground truth
        false_positives = 0
        for det_ts in detected_text_timestamps:
            found = False
            for gt_ts in gt_timestamps:
                if abs(det_ts - gt_ts) <= tolerance:
                    found = True
                    break
            if not found:
                false_positives += 1

        # Calculate precision, recall, F1
        precision = true_positives / (true_positives + false_positives) if (true_positives + false_positives) > 0 else 0.0
        recall = true_positives / (true_positives + false_negatives) if (true_positives + false_negatives) > 0 else 0.0
        f1_score = 2 * (precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0

        # Total clean duration
        total_clean = sum(e - s for s, e in clean_segments)

        # Success if clean footage >= audio duration (can use entire video)
        success = total_clean >= audio_dur

        result = {
            "video": video_path.name,
            "description": ground_truth.get("description", ""),
            "duration": duration,
            "scan_duration": audio_dur,
            "processing_time": processing_time,
            "fps": len(clean_segments) / processing_time if processing_time > 0 else 0,
            "true_positives": true_positives,
            "false_positives": false_positives,
            "false_negatives": false_negatives,
            "precision": precision,
            "recall": recall,
            "f1_score": f1_score,
            "total_clean_duration": total_clean,
            "clean_segments_count": len(clean_segments),
            "success": success,
            "status": "PASS" if success and f1_score >= 0.7 else "FAIL"
        }

        # Log results
        logger.info(f"Processing Time: {processing_time:.2f}s")
        logger.info(f"Precision: {precision:.2%} | Recall: {recall:.2%} | F1: {f1_score:.2%}")
        logger.info(f"Clean Footage: {total_clean:.2f}s / {audio_dur:.2f}s")
        logger.info(f"Status: {result['status']}")

        return result

    except Exception as e:
        logger.error(f"Benchmark failed for {video_path.name}: {e}")
        return {
            "video": video_path.name,
            "error": str(e),
            "status": "ERROR"
        }


async def run_benchmark_suite(test_dir: Path, ground_truth_file: Path = None):
    """
    Run full benchmark suite on test dataset

    Args:
        test_dir: Directory containing test videos
        ground_truth_file: JSON file with annotations (optional, auto-creates template if missing)
    """
    # Load or create ground truth
    if ground_truth_file is None:
        ground_truth_file = test_dir / "annotations.json"

    if not ground_truth_file.exists():
        logger.warning(f"Ground truth file not found: {ground_truth_file}")
        logger.info("Creating template annotations file...")
        create_annotation_template(test_dir, ground_truth_file)
        logger.warning("Please fill in annotations manually and re-run benchmark")
        return

    with open(ground_truth_file, "r", encoding="utf-8") as f:
        annotations = json.load(f)

    # Find all test videos
    video_files = []
    for ext in ["*.mp4", "*.avi", "*.mov", "*.mkv", "*.webm"]:
        video_files.extend(test_dir.glob(f"**/{ext}"))

    if not video_files:
        logger.error(f"No video files found in {test_dir}")
        return

    logger.info(f"Found {len(video_files)} test videos")

    # Initialize OCR processor
    ocr = OCRProcessor()

    # Run benchmarks
    results = []
    for video_file in video_files:
        stem = video_file.stem

        if stem not in annotations:
            logger.warning(f"No annotation for {video_file.name}, skipping")
            continue

        result = await benchmark_single_video(ocr, video_file, annotations[stem])
        results.append(result)

    # Calculate aggregate statistics
    if not results:
        logger.error("No benchmark results generated")
        return

    valid_results = [r for r in results if "error" not in r]

    if not valid_results:
        logger.error("All benchmarks failed")
        return

    avg_precision = sum(r["precision"] for r in valid_results) / len(valid_results)
    avg_recall = sum(r["recall"] for r in valid_results) / len(valid_results)
    avg_f1 = sum(r["f1_score"] for r in valid_results) / len(valid_results)
    avg_processing_time = sum(r["processing_time"] for r in valid_results) / len(valid_results)
    pass_count = sum(1 for r in valid_results if r["status"] == "PASS")
    pass_rate = pass_count / len(valid_results)

    # Create report
    report = {
        "timestamp": datetime.now().isoformat(),
        "test_directory": str(test_dir),
        "total_videos": len(video_files),
        "benchmarked": len(results),
        "aggregate": {
            "avg_precision": avg_precision,
            "avg_recall": avg_recall,
            "avg_f1_score": avg_f1,
            "avg_processing_time": avg_processing_time,
            "pass_rate": pass_rate,
            "pass_count": pass_count,
            "fail_count": len(valid_results) - pass_count
        },
        "details": results
    }

    # Save JSON report
    output_dir = Path("docs/benchmarks")
    output_dir.mkdir(parents=True, exist_ok=True)

    json_path = output_dir / f"ocr_benchmark_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    # Save Markdown report
    md_path = json_path.with_suffix(".md")
    generate_markdown_report(report, md_path)

    # Print summary
    print(f"\n{'='*60}")
    print("OCR BENCHMARK SUMMARY")
    print(f"{'='*60}")
    print(f"Total Videos:       {len(video_files)}")
    print(f"Benchmarked:        {len(results)}")
    print(f"Pass Rate:          {pass_rate:.1%} ({pass_count}/{len(valid_results)})")
    print(f"Avg Precision:      {avg_precision:.2%}")
    print(f"Avg Recall:         {avg_recall:.2%}")
    print(f"Avg F1 Score:       {avg_f1:.2%}")
    print(f"Avg Processing:     {avg_processing_time:.2f}s")
    print("\nReports saved:")
    print(f"  JSON: {json_path}")
    print(f"  MD:   {md_path}")
    print(f"{'='*60}\n")


def create_annotation_template(test_dir: Path, output_path: Path):
    """
    Create annotation template JSON for manual labeling
    """
    # Find all videos
    video_files = []
    for ext in ["*.mp4", "*.avi", "*.mov", "*.mkv", "*.webm"]:
        video_files.extend(test_dir.glob(f"**/{ext}"))

    # Create template
    annotations = {}
    for video_file in video_files:
        stem = video_file.stem
        category = video_file.parent.name  # Folder name (clean/dirty_bottom/etc)

        annotations[stem] = {
            "description": f"{category} - {stem}",
            "has_text": "dirty" in category.lower(),
            "text_timestamps": [],  # MANUALLY FILL: [5.2, 12.8, ...] timestamps where text appears
            "category": category
        }

    # Save template
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(annotations, f, indent=2)

    print(f"Created annotation template: {output_path}")
    print("\nPlease manually label text timestamps for each video:")
    print("  1. Watch each video")
    print("  2. Note timestamps where text appears")
    print("  3. Fill 'text_timestamps' array")
    print("  4. Re-run benchmark\n")


def generate_markdown_report(report: Dict, output_path: Path):
    """
    Generate human-readable Markdown report
    """
    md = f"""# OCR Benchmark Report

**Date:** {report['timestamp']}
**Test Directory:** {report['test_directory']}

## Summary

| Metric | Value |
|--------|-------|
| Total Videos | {report['total_videos']} |
| Benchmarked | {report['benchmarked']} |
| Pass Rate | {report['aggregate']['pass_rate']:.1%} ({report['aggregate']['pass_count']}/{report['aggregate']['pass_count'] + report['aggregate']['fail_count']}) |
| Avg Precision | {report['aggregate']['avg_precision']:.2%} |
| Avg Recall | {report['aggregate']['avg_recall']:.2%} |
| Avg F1 Score | {report['aggregate']['avg_f1_score']:.2%} |
| Avg Processing Time | {report['aggregate']['avg_processing_time']:.2f}s |

## Detailed Results

| Video | Status | Precision | Recall | F1 Score | Time (s) |
|-------|--------|-----------|--------|----------|----------|
"""

    for result in report['details']:
        if "error" in result:
            md += f"| {result['video']} | ERROR | - | - | - | - |\n"
        else:
            md += f"| {result['video']} | {result['status']} | {result['precision']:.2%} | {result['recall']:.2%} | {result['f1_score']:.2%} | {result['processing_time']:.2f} |\n"

    md += """
## Configuration

Check `config/settings.py` and `.env` for current OCR settings.

---

*Generated by OCR Benchmark Suite v1.0*
"""

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(md)


def main():
    parser = argparse.ArgumentParser(description="OCR System Benchmark Suite")
    parser.add_argument("--test-dir", type=Path, default=Path("data/ocr_test_clips"),
                        help="Directory containing test videos")
    parser.add_argument("--annotations", type=Path, default=None,
                        help="Path to annotations.json (default: <test-dir>/annotations.json)")
    parser.add_argument("--video", type=Path, default=None,
                        help="Benchmark single video (requires --annotations)")

    args = parser.parse_args()

    if args.video:
        # Single video benchmark
        if not args.annotations:
            print("Error: --annotations required for single video benchmark")
            return

        with open(args.annotations, "r") as f:
            annotations = json.load(f)

        stem = args.video.stem
        if stem not in annotations:
            print(f"Error: No annotation found for {stem}")
            return

        ocr = OCRProcessor()
        result = asyncio.run(benchmark_single_video(ocr, args.video, annotations[stem]))
        print(json.dumps(result, indent=2))

    else:
        # Full benchmark suite
        asyncio.run(run_benchmark_suite(args.test_dir, args.annotations))


if __name__ == "__main__":
    main()
