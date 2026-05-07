"""
Production-grade Metrics Tracking System.
Tracks pipeline performance, API usage, and business metrics.

Metrics Categories:
- Pipeline Performance (duration, success rate, retry count)
- API Usage (calls, tokens, costs)
- Content Quality (viral score, retention, deduplication hits)
- System Health (memory, CPU, disk)
"""

import time
import json
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, asdict, field
from datetime import datetime, timedelta
from collections import defaultdict
from loguru import logger

from config.settings import settings


@dataclass
class PipelineMetrics:
    """Metrics for a single pipeline run."""
    run_id: str
    start_time: float
    end_time: Optional[float] = None
    status: str = "running"  # running, success, failed

    # Pipeline Steps
    steps_completed: List[str] = field(default_factory=list)
    steps_failed: List[str] = field(default_factory=list)
    step_durations: Dict[str, float] = field(default_factory=dict)
    retry_count: int = 0

    # Content Metadata
    movie_title: Optional[str] = None
    tmdb_id: Optional[int] = None
    video_id: Optional[str] = None

    # API Usage
    openai_calls: int = 0
    openai_tokens: int = 0
    tmdb_calls: int = 0
    ocr_calls: int = 0
    tts_calls: int = 0

    # Performance
    ocr_duration: float = 0.0
    content_gen_duration: float = 0.0
    video_render_duration: float = 0.0
    download_duration: float = 0.0
    verify_duration: float = 0.0

    # Quality Metrics
    deduplication_hits: int = 0
    viral_hook_variant: Optional[str] = None

    # Errors
    error_message: Optional[str] = None
    error_type: Optional[str] = None

    def duration(self) -> float:
        """Calculate total duration in seconds."""
        if self.end_time:
            return self.end_time - self.start_time
        return time.time() - self.start_time

    def mark_success(self):
        """Mark pipeline run as successful."""
        self.status = "success"
        self.end_time = time.time()

    def mark_failure(self, error: Exception):
        """Mark pipeline run as failed."""
        self.status = "failed"
        self.end_time = time.time()
        self.error_message = str(error)
        self.error_type = type(error).__name__


@dataclass
class AggregatedMetrics:
    """Aggregated metrics across multiple runs."""
    period_start: str
    period_end: str

    # Volume
    total_runs: int = 0
    successful_runs: int = 0
    failed_runs: int = 0

    # Performance
    avg_duration: float = 0.0
    avg_retry_count: float = 0.0

    # API Usage
    total_openai_calls: int = 0
    total_openai_tokens: int = 0
    total_ocr_calls: int = 0
    total_tts_calls: int = 0

    # Quality
    deduplication_rate: float = 0.0

    # Errors
    error_breakdown: Dict[str, int] = field(default_factory=dict)

    @property
    def success_rate(self) -> float:
        if self.total_runs == 0:
            return 0.0
        return (self.successful_runs / self.total_runs) * 100


class MetricsCollector:
    """
    Centralized metrics collection and persistence.

    Features:
    - Real-time metric tracking
    - Aggregation over time windows
    - JSON export for dashboards
    - Memory-efficient storage
    """

    def __init__(self):
        self.metrics_dir = settings.root_dir / "metrics"
        self.metrics_dir.mkdir(exist_ok=True)

        # In-memory current runs
        self.active_runs: Dict[str, PipelineMetrics] = {}

        # Daily aggregation cache
        self._daily_cache: Optional[AggregatedMetrics] = None
        self._cache_date: Optional[str] = None

    def start_run(self, run_id: str) -> PipelineMetrics:
        """Start tracking a new pipeline run."""
        metrics = PipelineMetrics(
            run_id=run_id,
            start_time=time.time()
        )
        self.active_runs[run_id] = metrics
        logger.debug(f"Started metrics tracking for run: {run_id}")
        return metrics

    def end_run(self, run_id: str, success: bool = True, error: Optional[Exception] = None):
        """End tracking for a pipeline run."""
        if run_id not in self.active_runs:
            logger.warning(f"No active metrics for run: {run_id}")
            return

        metrics = self.active_runs[run_id]

        if success:
            metrics.mark_success()
        else:
            metrics.mark_failure(error or Exception("Unknown error"))

        # Persist to disk
        self._save_metrics(metrics)

        # Remove from active runs
        del self.active_runs[run_id]

        logger.info(
            f"Pipeline run {run_id} completed: "
            f"status={metrics.status}, duration={metrics.duration():.2f}s"
        )

    def record_api_call(
        self,
        run_id: str,
        api_type: str,
        tokens: int = 0
    ):
        """Record an API call."""
        if run_id not in self.active_runs:
            return

        metrics = self.active_runs[run_id]

        if api_type == "openai":
            metrics.openai_calls += 1
            metrics.openai_tokens += tokens
        elif api_type == "tmdb":
            metrics.tmdb_calls += 1
        elif api_type == "ocr":
            metrics.ocr_calls += 1
        elif api_type == "tts":
            metrics.tts_calls += 1

    def record_step_duration(
        self,
        run_id: str,
        step_name: str,
        duration: float
    ):
        """Record duration for a specific pipeline step."""
        if run_id not in self.active_runs:
            return

        metrics = self.active_runs[run_id]

        metrics.step_durations[step_name] = float(duration)
        if step_name not in metrics.steps_completed:
            metrics.steps_completed.append(step_name)

        step_key = step_name.lower()
        if "ocr" in step_key:
            metrics.ocr_duration += duration
        elif "content" in step_key or "trivia" in step_key:
            metrics.content_gen_duration += duration
        elif "render" in step_key or "video" in step_key:
            metrics.video_render_duration += duration
        elif "download" in step_key:
            metrics.download_duration += duration
        elif "verify" in step_key:
            metrics.verify_duration += duration

    def mark_step_failed(self, run_id: str, step_name: str):
        """Mark a step as failed for the active run."""
        if run_id not in self.active_runs:
            return
        metrics = self.active_runs[run_id]
        if step_name not in metrics.steps_failed:
            metrics.steps_failed.append(step_name)

    def _save_metrics(self, metrics: PipelineMetrics):
        """Persist metrics to disk (daily JSONL files)."""
        date_str = datetime.now().strftime("%Y-%m-%d")
        metrics_file = self.metrics_dir / f"metrics_{date_str}.jsonl"

        try:
            with open(metrics_file, "a", encoding="utf-8") as f:
                json.dump(asdict(metrics), f)
                f.write("\n")
        except Exception as e:
            logger.error(f"Failed to save metrics: {e}")

    def get_daily_metrics(self, date: Optional[str] = None) -> AggregatedMetrics:
        """Get aggregated metrics for a specific day."""
        if date is None:
            date = datetime.now().strftime("%Y-%m-%d")

        # Check cache
        if self._cache_date == date and self._daily_cache:
            return self._daily_cache

        metrics_file = self.metrics_dir / f"metrics_{date}.jsonl"

        if not metrics_file.exists():
            return AggregatedMetrics(
                period_start=f"{date} 00:00:00",
                period_end=f"{date} 23:59:59"
            )

        # Parse JSONL
        runs: List[PipelineMetrics] = []
        try:
            with open(metrics_file, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        data = json.loads(line)
                        runs.append(PipelineMetrics(**data))
        except Exception as e:
            logger.error(f"Failed to load metrics: {e}")
            return AggregatedMetrics(
                period_start=f"{date} 00:00:00",
                period_end=f"{date} 23:59:59"
            )

        # Aggregate
        agg = AggregatedMetrics(
            period_start=f"{date} 00:00:00",
            period_end=f"{date} 23:59:59",
            total_runs=len(runs),
            successful_runs=sum(1 for r in runs if r.status == "success"),
            failed_runs=sum(1 for r in runs if r.status == "failed"),
            avg_duration=sum(r.duration() for r in runs) / len(runs) if runs else 0,
            avg_retry_count=sum(r.retry_count for r in runs) / len(runs) if runs else 0,
            total_openai_calls=sum(r.openai_calls for r in runs),
            total_openai_tokens=sum(r.openai_tokens for r in runs),
            total_ocr_calls=sum(r.ocr_calls for r in runs),
            total_tts_calls=sum(r.tts_calls for r in runs),
            deduplication_rate=(sum(r.deduplication_hits for r in runs) / len(runs) * 100) if runs else 0
        )

        # Error breakdown
        error_counts = defaultdict(int)
        for r in runs:
            if r.error_type:
                error_counts[r.error_type] += 1
        agg.error_breakdown = dict(error_counts)

        # Cache
        self._daily_cache = agg
        self._cache_date = date

        return agg

    def export_dashboard(self, days: int = 7) -> Dict[str, Any]:
        """Export metrics for dashboard visualization."""
        end_date = datetime.now()
        daily_metrics = []

        for i in range(days):
            date = (end_date - timedelta(days=i)).strftime("%Y-%m-%d")
            metrics = self.get_daily_metrics(date)
            daily_metrics.append({
                "date": date,
                "total_runs": metrics.total_runs,
                "success_rate": metrics.success_rate,
                "avg_duration": metrics.avg_duration,
                "openai_tokens": metrics.total_openai_tokens
            })

        return {
            "period": f"{days} days",
            "daily_breakdown": daily_metrics,
            "generated_at": datetime.now().isoformat()
        }


# Global metrics collector instance
_metrics_collector: Optional[MetricsCollector] = None


def get_metrics_collector() -> MetricsCollector:
    """Get singleton metrics collector."""
    global _metrics_collector
    if _metrics_collector is None:
        _metrics_collector = MetricsCollector()
    return _metrics_collector
