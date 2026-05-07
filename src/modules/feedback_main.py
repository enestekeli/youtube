"""
Feedback Loop Orchestrator.
Closes the loop between content generation and content performance.

Flow:
1. Query analytics DB for videos with experiment data
2. For videos with youtube_video_id: fetch real metrics from YouTube Analytics API
3. For videos without youtube_video_id: use local proxy metrics (processing_time, file_size)
4. Calculate per-variant performance scores
5. Adjust experiment weights towards better-performing variants
"""
import weakref
from loguru import logger
from typing import Dict, List
import sqlite3
from pathlib import Path
from collections import defaultdict
import time

from config.settings import settings
from modules.analytics_client import YouTubeAnalyticsClient


class FeedbackLoop:
    """Optimizes A/B test weights based on video performance data.

    Holds a *weak* reference to the orchestrator to break the
    ``orchestrator → feedback → orchestrator`` reference cycle.
    Use the ``orchestrator`` property for safe access — it raises
    RuntimeError if the orchestrator has already been collected.
    """

    def __init__(self, orchestrator):
        self._orchestrator_ref = weakref.ref(orchestrator)
        self.analytics_client = YouTubeAnalyticsClient()
        # Keep a direct reference to the registry (it outlives this loop).
        self.registry = orchestrator.registry
        self.analytics_db = Path("analytics.db")

    @property
    def orchestrator(self):
        orch = self._orchestrator_ref()
        if orch is None:
            raise RuntimeError(
                "FeedbackLoop: orchestrator has been garbage-collected. "
                "Ensure the orchestrator outlives the FeedbackLoop instance."
            )
        return orch
    
    def run_daily_optimization(self):
        """
        Main entry point for daily optimization.
        1. Collect performance data (YouTube API or local proxy)
        2. Correlate with experiment variants
        3. Adjust weights for better-performing variants
        """
        logger.info("=" * 50)
        logger.info("Starting Feedback Loop Optimization...")
        logger.info("=" * 50)
        
        # 1. Get variant performance data
        variant_scores = self._collect_variant_performance()
        
        if not variant_scores:
            logger.warning("FeedbackLoop: No variant performance data available. Skipping.")
            return
        
        # 2. Optimize each experiment
        for experiment_name, scores in variant_scores.items():
            self._optimize_experiment(experiment_name, scores)
        
        logger.success("Feedback Loop Optimization completed.")
    
    def _collect_variant_performance(self) -> Dict[str, Dict[str, List[float]]]:
        """
        Collect performance scores per variant from analytics DB.
        
        Returns:
            {experiment_name: {variant_name: [score1, score2, ...]}}
        """
        if not self.analytics_db.exists():
            logger.warning("FeedbackLoop: analytics.db not found.")
            return {}
        
        conn = sqlite3.connect(self.analytics_db)
        conn.row_factory = sqlite3.Row
        
        # Get all videos with hook_variant data
        rows = conn.execute(
            """
            SELECT hook_variant, thumbnail_variant, title_variant, tts_voice, youtube_video_id,
                   processing_time, movie_title
            FROM videos 
            WHERE hook_variant IS NOT NULL AND hook_variant != ''
            ORDER BY timestamp DESC
            LIMIT ?
            """,
            (int(settings.feedback_recent_videos_limit),),
        ).fetchall()
        conn.close()
        
        if not rows:
            logger.info("FeedbackLoop: No videos with experiment data found.")
            return {}
        
        logger.info(f"FeedbackLoop: Found {len(rows)} videos with experiment data.")
        
        # Try YouTube Analytics for real metrics
        youtube_metrics = self._fetch_youtube_metrics(rows)

        # Build per-variant score lists
        result = defaultdict(lambda: defaultdict(list))

        for row in rows:
            hook_v = row["hook_variant"]
            thumb_v = row["thumbnail_variant"]
            title_v = row["title_variant"]
            tts_v = row["tts_voice"]
            yt_id = row["youtube_video_id"]

            score = self._composite_score(youtube_metrics.get(yt_id) if yt_id else None)

            if hook_v:
                result["viral_hook_style"][hook_v].append(score)
            if thumb_v:
                result["thumbnail_style"][thumb_v].append(score)
            if title_v:
                result["title_style"][title_v].append(score)
            if tts_v:
                result["tts_voice"][tts_v].append(score)

        return dict(result)

    @staticmethod
    def _composite_score(metrics: Dict | None) -> float:
        """Compute a single performance score from YouTube Analytics metrics.

        Primary formula (all Shorts signals available):
          avg_view_percentage * (1 + engagement_rate)
        where engagement_rate = (likes + comments + shares) / max(views, 1)

        - avg_view_percentage: how much of the video viewers actually watch (retention).
        - engagement_rate: likes/comments/shares ratio (viral signal).

        Fallback chain:
          • All available  → avg_view_pct * (1 + engagement_rate)
          • Only retention → avg_view_percentage
          • Only views     → log-normalised views
          • Nothing        → 1.0 neutral (no bias applied)
        """
        if not metrics:
            return 1.0

        avg_view_pct = metrics.get("avg_view_percentage")
        views = metrics.get("views")
        likes = metrics.get("likes", 0) or 0
        comments = metrics.get("comments", 0) or 0
        shares = metrics.get("shares", 0) or 0

        engagement_rate = 0.0
        if views and views > 0:
            engagement_rate = (likes + comments + shares) / float(views)

        if avg_view_pct is not None:
            boost = 1.0 + min(engagement_rate * 10, 1.0)
            score = float(avg_view_pct) * boost
            return min(2.0, score)

        if views is not None:
            import math
            return min(1.0, math.log10(max(1, int(views))) / 6.0)

        return 1.0  # No data — neutral
    
    def _fetch_youtube_metrics(self, rows) -> Dict[str, Dict]:
        """
        Try to fetch YouTube Analytics metrics for videos with youtube_video_id.
        Returns {youtube_id: {views, avg_duration}} or empty dict on auth failure.
        """
        # Collect unique YouTube IDs
        yt_ids = [r["youtube_video_id"] for r in rows 
                  if r["youtube_video_id"] and r["youtube_video_id"].strip()]
        # Preserve order while removing duplicates to reduce API calls/log noise.
        yt_ids = list(dict.fromkeys(yt_ids))
        
        if not yt_ids:
            logger.info("FeedbackLoop: No YouTube video IDs found. Using local proxy scores.")
            return {}
        
        # Try authentication
        if not self.analytics_client.authenticate():
            logger.warning(
                "FeedbackLoop: YouTube Auth failed (client_secret.json missing?). "
                "Using local proxy scores — weights will only adjust once YouTube data is available."
            )
            return {}
        
        metrics = {}
        started_at = time.time()
        total = len(yt_ids)
        logger.info(f"FeedbackLoop: Fetching YouTube metrics for {total} unique videos...")

        for idx, yt_id in enumerate(yt_ids, start=1):
            if idx == 1 or idx % 10 == 0 or idx == total:
                logger.info(f"FeedbackLoop: YouTube metrics progress {idx}/{total} (current={yt_id})")
            try:
                data = self.analytics_client.get_video_metrics(yt_id)
                if self.analytics_client.analytics_api_disabled:
                    break
                if data:
                    metrics[yt_id] = data
            except Exception as e:
                logger.warning(f"FeedbackLoop: Failed to fetch metrics for {yt_id}: {e}")
        
        elapsed = time.time() - started_at
        logger.info(
            f"FeedbackLoop: Fetched YouTube metrics for {len(metrics)}/{len(yt_ids)} videos "
            f"in {elapsed:.1f}s."
        )
        return metrics
    
    def _optimize_experiment(self, experiment_name: str, scores: Dict[str, List[float]]):
        """
        Adjust weights for an experiment based on variant performance scores.
        
        Strategy:
        - Calculate mean score per variant
        - Identify best and worst performers
        - Boost best by WEIGHT_ADJUSTMENT, penalize worst
        - Normalize weights via ExperimentManager
        """
        exp_manager = self.orchestrator.experiments
        experiment = exp_manager.experiments.get(experiment_name)
        
        if not experiment:
            logger.warning(f"FeedbackLoop: Experiment '{experiment_name}' not found.")
            return
        
        # Check minimum sample size
        total_samples = sum(len(v) for v in scores.values())
        min_samples = int(settings.feedback_min_samples)
        variants_with_data = {k: v for k, v in scores.items() if len(v) >= min_samples}
        
        if len(variants_with_data) < 2:
            logger.info(
                f"FeedbackLoop: '{experiment_name}' needs more data. "
                f"Have {total_samples} samples across {len(scores)} variants "
                f"(need {min_samples}+ per variant)."
            )
            return
        
        # Calculate mean scores
        means = {k: sum(v) / len(v) for k, v in variants_with_data.items()}
        
        best_variant = max(means, key=means.get)
        worst_variant = min(means, key=means.get)
        
        # Only adjust if there's a meaningful difference
        if best_variant == worst_variant:
            logger.info(f"FeedbackLoop: '{experiment_name}' — all variants performing equally.")
            return
        
        logger.info(
            f"FeedbackLoop: '{experiment_name}' performance — "
            f"Best: {best_variant} (avg: {means[best_variant]:.2f}), "
            f"Worst: {worst_variant} (avg: {means[worst_variant]:.2f})"
        )
        
        # Adjust weights
        new_weights = experiment.variants.copy()
        weight_delta = float(settings.feedback_weight_adjustment)
        
        if best_variant in new_weights:
            new_weights[best_variant] += weight_delta
        if worst_variant in new_weights:
            new_weights[worst_variant] = max(
                float(settings.feedback_min_variant_weight),
                new_weights[worst_variant] - weight_delta,
            )
        
        # Log before/after
        logger.info(f"  Before: {experiment.variants}")
        exp_manager.update_weights(experiment_name, new_weights)
        logger.success(f"  After:  {exp_manager.experiments[experiment_name].variants}")
