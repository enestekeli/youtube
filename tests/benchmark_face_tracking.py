"""
Face Tracking Benchmark Test
=============================

Automated benchmark system for face tracking performance validation.

Usage:
    python tests/benchmark_face_tracking.py --test-dir data/test_clips/
    python tests/benchmark_face_tracking.py --video path/to/video.mp4

Output:
    - Console report
    - JSON results: docs/benchmarks/YYYY-MM-DD_HH-MM-SS_results.json
    - Markdown report: docs/benchmarks/YYYY-MM-DD_HH-MM-SS_results.md
"""

import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

import time
import json
import argparse
from datetime import datetime
from typing import List, Dict, Any
import cv2
import numpy as np

from src.modules.smart_crop import smart_cropper
from loguru import logger


class FaceTrackingBenchmark:
    """Benchmark suite for face tracking performance"""

    def __init__(self, output_dir: Path = None):
        self.output_dir = output_dir or Path("docs/benchmarks")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.results = []

    def benchmark_single_video(
        self,
        video_path: Path,
        target_w: int = 1440,
        target_h: int = 1920
    ) -> Dict[str, Any]:
        """
        Benchmark face tracking on a single video

        Returns:
            dict: Benchmark metrics
        """
        logger.info(f"Benchmarking: {video_path.name}")

        # Open video
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            return {"error": f"Could not open video: {video_path}"}

        fps = cap.get(cv2.CAP_PROP_FPS)
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        duration = frame_count / fps if fps > 0 else 0

        # Test face detection on sample frames
        start_time = time.time()

        sample_count = min(30, frame_count)  # Sample 30 frames max
        sample_indices = np.linspace(0, frame_count - 1, sample_count, dtype=int)

        face_detections = 0
        total_faces = 0
        processing_times = []

        for idx in sample_indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            success, frame = cap.read()

            if not success:
                continue

            # Measure detection time
            detect_start = time.time()

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            gray = cv2.equalizeHist(gray)

            if smart_cropper.face_cascade:
                faces = smart_cropper.face_cascade.detectMultiScale(
                    gray, 1.1, 5, minSize=(52, 52)
                )
                if len(faces) > 0:
                    face_detections += 1
                    total_faces += len(faces)

            detect_time = time.time() - detect_start
            processing_times.append(detect_time)

        cap.release()

        # Generate tracking expression (full pipeline test)
        pipeline_start = time.time()
        try:
            crop_expr = smart_cropper.get_dynamic_crop_expr(
                video_path,
                start_time=0.0,
                end_time=min(15.0, duration),  # Test first 15 seconds
                target_w=target_w,
                target_h=target_h
            )
            pipeline_success = True
            expression_length = len(crop_expr)
        except Exception as e:
            pipeline_success = False
            expression_length = 0
            logger.error(f"Pipeline failed: {e}")

        pipeline_time = time.time() - pipeline_start
        total_time = time.time() - start_time

        # Calculate metrics
        detection_rate = (face_detections / sample_count * 100) if sample_count > 0 else 0
        avg_detection_time = np.mean(processing_times) if processing_times else 0
        avg_faces_per_detection = total_faces / face_detections if face_detections > 0 else 0

        result = {
            "video_name": video_path.name,
            "video_path": str(video_path),
            "duration_seconds": duration,
            "frame_count": frame_count,
            "fps": fps,
            "samples_tested": sample_count,
            "face_detections": face_detections,
            "detection_rate_percent": round(detection_rate, 2),
            "total_faces_detected": total_faces,
            "avg_faces_per_detection": round(avg_faces_per_detection, 2),
            "avg_detection_time_ms": round(avg_detection_time * 1000, 2),
            "pipeline_time_seconds": round(pipeline_time, 3),
            "total_processing_time_seconds": round(total_time, 3),
            "pipeline_success": pipeline_success,
            "expression_length": expression_length,
            "timestamp": datetime.now().isoformat()
        }

        return result

    def benchmark_directory(
        self,
        test_dir: Path,
        target_w: int = 1440,
        target_h: int = 1920
    ) -> List[Dict[str, Any]]:
        """
        Benchmark all videos in a directory

        Args:
            test_dir: Directory containing test videos
            target_w: Target width
            target_h: Target height

        Returns:
            List of benchmark results
        """
        video_extensions = {'.mp4', '.avi', '.mov', '.mkv', '.webm'}
        video_files = [
            f for f in test_dir.rglob('*')
            if f.suffix.lower() in video_extensions
        ]

        if not video_files:
            logger.warning(f"No video files found in {test_dir}")
            return []

        logger.info(f"Found {len(video_files)} videos to benchmark")

        results = []
        for video_path in video_files:
            result = self.benchmark_single_video(video_path, target_w, target_h)
            results.append(result)
            self.results.append(result)

        return results

    def generate_report(self, results: List[Dict[str, Any]]) -> str:
        """
        Generate markdown report from benchmark results

        Args:
            results: List of benchmark results

        Returns:
            Markdown formatted report
        """
        if not results:
            return "# Benchmark Report\n\nNo results to report."

        # Aggregate statistics
        total_videos = len(results)
        successful_pipelines = sum(1 for r in results if r.get("pipeline_success", False))
        avg_detection_rate = np.mean([r["detection_rate_percent"] for r in results])
        avg_pipeline_time = np.mean([r["pipeline_time_seconds"] for r in results])

        report = f"""# Face Tracking Benchmark Report

**Generated:** {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}

## Summary

| Metric | Value |
|--------|-------|
| Total Videos Tested | {total_videos} |
| Successful Pipeline Runs | {successful_pipelines} / {total_videos} ({successful_pipelines/total_videos*100:.1f}%) |
| Average Face Detection Rate | {avg_detection_rate:.2f}% |
| Average Pipeline Time | {avg_pipeline_time:.3f}s |

## Individual Results

| Video | Duration | FPS | Detection Rate | Avg Det. Time | Pipeline Time | Status |
|-------|----------|-----|----------------|---------------|---------------|--------|
"""

        for r in results:
            status = "✅" if r.get("pipeline_success", False) else "❌"
            report += f"| {r['video_name'][:30]} | {r['duration_seconds']:.1f}s | {r['fps']:.0f} | {r['detection_rate_percent']:.1f}% | {r['avg_detection_time_ms']:.1f}ms | {r['pipeline_time_seconds']:.2f}s | {status} |\n"

        report += f"""

## Detailed Metrics

### Face Detection Performance

**Observations:**
- Total samples analyzed: {sum(r['samples_tested'] for r in results)}
- Total face detections: {sum(r['face_detections'] for r in results)}
- Average faces per detection: {np.mean([r['avg_faces_per_detection'] for r in results if r['avg_faces_per_detection'] > 0]):.2f}

### Processing Time Breakdown

**Average Times:**
- Face detection: {np.mean([r['avg_detection_time_ms'] for r in results]):.2f}ms per frame
- Full pipeline: {avg_pipeline_time:.3f}s per video segment (15s max)

### Success Rates

**Pipeline Success:** {successful_pipelines}/{total_videos} ({successful_pipelines/total_videos*100:.1f}%)

## Recommendations

Based on these benchmark results:

1. **Detection Rate:** {"✅ Good" if avg_detection_rate > 80 else "⚠️ Needs improvement"}
   - Current: {avg_detection_rate:.1f}%
   - Target: >85%

2. **Processing Speed:** {"✅ Good" if avg_pipeline_time < 5 else "⚠️ Slow"}
   - Current: {avg_pipeline_time:.2f}s
   - Target: <5s for 15s video

3. **Next Steps:**
   - {"Consider testing with more diverse video content" if total_videos < 20 else "Sufficient test coverage"}
   - {"Investigate pipeline failures" if successful_pipelines < total_videos else "All pipelines successful"}

---

**Test Configuration:**
- Target Resolution: 1440x1920
- Sample Rate: 30 frames per video (max)
- Face Detection: OpenCV Haar Cascade
- Min Face Size: 52x52 pixels

**System Information:**
- Python Version: {sys.version.split()[0]}
- OpenCV Version: {cv2.__version__}
- NumPy Version: {np.__version__}
"""

        return report

    def save_results(self, results: List[Dict[str, Any]]):
        """
        Save benchmark results to JSON and Markdown files

        Args:
            results: List of benchmark results
        """
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")

        # Save JSON
        json_path = self.output_dir / f"{timestamp}_results.json"
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump({
                "timestamp": datetime.now().isoformat(),
                "total_videos": len(results),
                "results": results
            }, f, indent=2)
        logger.info(f"✅ Saved JSON results: {json_path}")

        # Save Markdown
        md_path = self.output_dir / f"{timestamp}_results.md"
        report = self.generate_report(results)
        md_path.write_text(report, encoding='utf-8')
        logger.info(f"✅ Saved Markdown report: {md_path}")

        return json_path, md_path


def main():
    """Main benchmark entry point"""
    parser = argparse.ArgumentParser(
        description="Face Tracking Benchmark Test",
        formatter_class=argparse.RawDescriptionHelpFormatter
    )

    parser.add_argument(
        '--test-dir',
        type=Path,
        help='Directory containing test videos'
    )
    parser.add_argument(
        '--video',
        type=Path,
        help='Single video file to benchmark'
    )
    parser.add_argument(
        '--width',
        type=int,
        default=1440,
        help='Target video width (default: 1440)'
    )
    parser.add_argument(
        '--height',
        type=int,
        default=1920,
        help='Target video height (default: 1920)'
    )

    args = parser.parse_args()

    if not args.test_dir and not args.video:
        parser.error("Either --test-dir or --video must be specified")

    # Initialize benchmark
    benchmark = FaceTrackingBenchmark()

    # Run benchmarks
    if args.video:
        logger.info(f"🎯 Benchmarking single video: {args.video}")
        results = [benchmark.benchmark_single_video(args.video, args.width, args.height)]
    else:
        logger.info(f"🎯 Benchmarking directory: {args.test_dir}")
        results = benchmark.benchmark_directory(args.test_dir, args.width, args.height)

    # Generate and save report
    if results:
        logger.info("\n" + "="*80)
        logger.info("📊 BENCHMARK SUMMARY")
        logger.info("="*80)

        # Print summary to console
        print(benchmark.generate_report(results))

        # Save to files
        json_path, md_path = benchmark.save_results(results)

        logger.info("="*80)
        logger.info("📁 Results saved:")
        logger.info(f"   JSON: {json_path}")
        logger.info(f"   Markdown: {md_path}")
        logger.info("="*80)

    else:
        logger.error("❌ No benchmark results generated")
        sys.exit(1)


if __name__ == "__main__":
    main()
