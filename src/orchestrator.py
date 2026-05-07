"""
Main orchestrator for YouTube Shorts automation
"""

from pathlib import Path
from typing import Optional, Any
import time
import asyncio
import os
import sys
import inspect

from loguru import logger
from tqdm import tqdm

from config.settings import settings
from modules.tmdb import TMDBClient
from modules.content import ContentGenerator
from modules.audio import AudioPipeline
from modules.subtitle import SubtitleBuilder
from modules.ocr import OCRProcessor
from modules.video import VideoPipeline
from modules.metadata import MetadataGenerator
from modules.thumbnail import ThumbnailGenerator
from modules.analytics import AnalyticsTracker
from utils.cleanup import CleanupManager
from utils.ffmpeg_wrapper import get_video_duration
from utils.failure_tracker import FailureTracker
from policies.retry_policy import RetryPolicy
from policies.clip_selection_policy import ClipSelectionPolicy
from database.registry import VideoRegistry
from database.run_registry import RunRegistry
from database.channel_quality_registry import ChannelQualityRegistry
from pipeline.context import PipelineContext
from pipeline.executor import PipelineExecutor
from pipeline.steps import build_steps
from utils.semantic_dedupe import SemanticDeduper


from utils.experiments import ExperimentManager
from modules.feedback_main import FeedbackLoop
from modules.monitoring import AlertManager
from modules.observability_dashboard import ObservabilityDashboard
from utils.metrics import get_metrics_collector
from utils.cost_tracker import get_cost_tracker
from utils.exceptions import ContentQualityError

class ShortsOrchestrator:
    """Main orchestrator for the automation pipeline"""

    def __init__(
        self,
        tmdb: Optional[TMDBClient] = None,
        content: Optional[ContentGenerator] = None,
        audio: Optional[AudioPipeline] = None,
        subtitle: Optional[SubtitleBuilder] = None,
        ocr: Optional[OCRProcessor] = None,
        video: Optional[VideoPipeline] = None,
        metadata: Optional[MetadataGenerator] = None,
        thumbnail: Optional[ThumbnailGenerator] = None,
        analytics: Optional[AnalyticsTracker] = None,
        cleanup: Optional[CleanupManager] = None,
        failure_tracker: Optional[FailureTracker] = None,
        retry_policy: Optional[RetryPolicy] = None,
        clip_policy: Optional[ClipSelectionPolicy] = None,
        registry: Optional[VideoRegistry] = None,
        run_registry: Optional[RunRegistry] = None,
        channel_quality_registry: Optional[ChannelQualityRegistry] = None,
        semantic_dedupe: Optional[SemanticDeduper] = None,
        experiments: Optional[ExperimentManager] = None,
        feedback: Optional[FeedbackLoop] = None,
        alert_manager: Optional[AlertManager] = None,
        observability: Optional[ObservabilityDashboard] = None,
        metrics_collector: Optional[Any] = None,
        cost_tracker: Optional[Any] = None,
        youtube_uploader: Optional[Any] = None,
        instagram_uploader: Optional[Any] = None,
        tiktok_uploader: Optional[Any] = None,
        facebook_uploader: Optional[Any] = None,
        upload_registry: Optional[Any] = None,
    ):
        # Initialize modules (DI-friendly: injected instances override defaults)
        self.tmdb = tmdb or TMDBClient()
        self.content = content or ContentGenerator()
        self.audio = audio or AudioPipeline()
        self.subtitle = subtitle or SubtitleBuilder()
        self.ocr = ocr or OCRProcessor()
        self.video = video or VideoPipeline()
        self.metadata = metadata or MetadataGenerator()
        self.thumbnail = thumbnail or ThumbnailGenerator()
        self.analytics = analytics or AnalyticsTracker()
        self.cleanup = cleanup or CleanupManager()
        self.failure_tracker = failure_tracker or FailureTracker(failure_limit=settings.failure_threshold)
        self.retry_policy = retry_policy or RetryPolicy(self.failure_tracker)
        self.clip_policy = clip_policy or ClipSelectionPolicy(self.failure_tracker)
        self.registry = registry or VideoRegistry()
        self.run_registry = run_registry or RunRegistry()
        self.channel_quality_registry = channel_quality_registry or ChannelQualityRegistry()
        self.semantic_dedupe = semantic_dedupe or SemanticDeduper(db_path=str(self.registry.db_path))
        self.experiments = experiments or ExperimentManager()
        self.alert_manager = alert_manager or AlertManager()
        self.observability = observability or ObservabilityDashboard()
        self.last_ocr_detected_text = ""
        self.feedback = feedback or FeedbackLoop(self)

        from modules.trends import TrendManager
        self.trend_manager = TrendManager()

        # Production monitoring & tracking
        self.metrics_collector = metrics_collector or get_metrics_collector()
        self.cost_tracker = cost_tracker or get_cost_tracker(
            daily_budget=float(settings.cost_daily_budget_usd),
            monthly_budget=float(settings.cost_monthly_budget_usd),
        )

        # Social media upload modules (injectable)
        self.youtube_uploader = youtube_uploader
        self.instagram_uploader = instagram_uploader
        self.tiktok_uploader = tiktok_uploader
        self.facebook_uploader = facebook_uploader
        self.upload_registry = upload_registry

        # Initialize upload modules if enabled and not injected
        if self.youtube_uploader is None and settings.youtube_upload_enabled:
            from modules.upload.youtube_uploader import YouTubeUploader
            self.youtube_uploader = YouTubeUploader()
            logger.info("YouTube uploader initialized")

        if self.instagram_uploader is None and settings.instagram_upload_enabled:
            from modules.upload.instagram_uploader import InstagramUploader
            self.instagram_uploader = InstagramUploader()
            logger.info("Instagram uploader initialized")

        if self.tiktok_uploader is None and settings.tiktok_upload_enabled:
            from modules.upload.tiktok_uploader import TikTokUploader
            self.tiktok_uploader = TikTokUploader()
            logger.info("TikTok uploader initialized")

        if self.facebook_uploader is None and settings.facebook_upload_enabled:
            from modules.upload.facebook_uploader import FacebookUploader
            self.facebook_uploader = FacebookUploader()
            logger.info("Facebook uploader initialized")

        # Initialize upload registry if any platform is active and no registry injected
        any_upload_active = any(
            [
                settings.youtube_upload_enabled,
                settings.instagram_upload_enabled,
                settings.tiktok_upload_enabled,
                settings.facebook_upload_enabled,
                self.youtube_uploader is not None,
                self.instagram_uploader is not None,
                self.tiktok_uploader is not None,
                self.facebook_uploader is not None,
            ]
        )
        if self.upload_registry is None and any_upload_active:
            from database.upload_registry import UploadRegistry
            self.upload_registry = UploadRegistry()
            logger.info("Upload registry initialized")

        # Ensure directories exist
        settings.data_dir.mkdir(exist_ok=True)
        settings.output_dir.mkdir(exist_ok=True)
        settings.log_dir.mkdir(exist_ok=True)

    @staticmethod
    def _tqdm_disabled() -> bool:
        if os.environ.get("TQDM_DISABLE", "").lower() in {"1", "true", "yes"}:
            return True
        try:
            return not sys.stderr.isatty()
        except Exception:
            return True

    def _init_run_context(
        self,
        attempt: int,
        clip_url: Optional[str],
        start_time: float,
        session_id: str,
        preferred_clip_info: Optional[dict] = None,
    ) -> tuple[str, str, PipelineContext]:
        import uuid

        run_id = str(uuid.uuid4())
        pipeline_metrics = self.metrics_collector.start_run(run_id)

        ctx = PipelineContext(
            run_id=run_id,
            session_id=session_id,
            attempt=attempt,
            clip_url=clip_url,
        )
        ctx.set("start_time", start_time)
        ctx.set("metrics", pipeline_metrics)
        if preferred_clip_info:
            ctx.set("preferred_clip_info", preferred_clip_info)
        return run_id, session_id, ctx

    async def _execute_steps(self, steps, ctx: PipelineContext, attempt: int) -> None:
        with tqdm(
            total=len(steps),
            desc=f"Pipeline (Attempt {attempt})",
            unit="step",
            disable=self._tqdm_disabled(),
        ) as pbar:
            executor = PipelineExecutor(steps, self.run_registry)
            await executor.run(ctx, pbar=pbar)

    def _record_success_metrics(self, run_id: str, ctx: PipelineContext, attempt: int) -> None:
        pipeline_metrics = ctx.get("metrics")
        if pipeline_metrics:
            metadata = ctx.get("metadata", {})
            pipeline_metrics.movie_title = metadata.get("title")
            pipeline_metrics.tmdb_id = metadata.get("tmdb_id")
            pipeline_metrics.video_id = ctx.get("video_id")
            pipeline_metrics.retry_count = attempt - 1
            pipeline_metrics.steps_completed = list(ctx.get("steps_completed", []) or [])
            pipeline_metrics.steps_failed = list(ctx.get("steps_failed", []) or [])
            pipeline_metrics.step_durations = dict(ctx.get("step_durations", {}) or {})
            for step_name, duration in pipeline_metrics.step_durations.items():
                self.metrics_collector.record_step_duration(
                    run_id=run_id,
                    step_name=step_name,
                    duration=float(duration),
                )

        self.metrics_collector.end_run(run_id, success=True)
        try:
            self.observability.refresh(days=int(settings.observability_refresh_days))
        except Exception as e:
            logger.warning(f"Observability dashboard refresh failed (success path): {e}")

    def _record_failure_metrics(self, run_id: Optional[str], ctx: Optional[PipelineContext], error: Exception) -> None:
        if not run_id:
            return
        try:
            if ctx:
                step_durations = dict(ctx.get("step_durations", {}) or {})
                for step_name, duration in step_durations.items():
                    self.metrics_collector.record_step_duration(
                        run_id=run_id,
                        step_name=step_name,
                        duration=float(duration),
                    )
                for failed_step in (ctx.get("steps_failed", []) or []):
                    self.metrics_collector.mark_step_failed(run_id, failed_step)

            self.metrics_collector.end_run(run_id, success=False, error=error)
            try:
                self.observability.refresh(days=int(settings.observability_refresh_days))
            except Exception as e_dash:
                logger.warning(f"Observability dashboard refresh failed (failure path): {e_dash}")
        except Exception:
            pass

    def _resolve_next_clip_url(
        self,
        error: Exception,
        ctx: Optional[PipelineContext],
        current_clip_url: Optional[str],
        transient_clip_failures: dict[str, int],
    ) -> Optional[str]:
        if isinstance(error, ContentQualityError):
            return None

        if ctx and ctx.clip_url:
            next_clip_url = ctx.clip_url
            error_code = str(getattr(error, "code", "") or "").upper()
            if "CLIP_NETWORK_TIMEOUT" in error_code or "CLIP_DOWNLOAD_ERROR" in error_code:
                fail_count = transient_clip_failures.get(next_clip_url, 0) + 1
                transient_clip_failures[next_clip_url] = fail_count
                if fail_count >= 2:
                    logger.warning(
                        f"Switching clip after repeated transient failures: {next_clip_url} "
                        f"(count={fail_count})"
                    )
                    return None
            return next_clip_url

        return current_clip_url

    async def run_pipeline(self, clip_url: Optional[str] = None) -> Path:
        """
        Run the complete automation pipeline with retry logic
        """
        logger.info("=" * 60)
        logger.info("Starting YouTube Shorts Automation Pipeline")
        logger.info("=" * 60)

        attempt = 0
        last_error = None
        current_clip_url = clip_url
        preferred_clip_info: Optional[dict] = None
        transient_clip_failures: dict[str, int] = {}

        import uuid
        session_id = str(uuid.uuid4())[:8]

        while True:
            attempt += 1
            if attempt > 1:
                logger.warning(f"\nRETRY ATTEMPT {attempt}")
                logger.warning("-" * 30)
                await asyncio.sleep(2)

            # Reset per-attempt OCR state so a previous attempt's detection result
            # does not bleed into the next attempt's context.
            self.last_ocr_detected_text = ""

            # Build fresh step instances per attempt to prevent cross-retry state leakage.
            steps = build_steps(self)

            start_time = time.time()
            ctx: Optional[PipelineContext] = None
            run_id: Optional[str] = None

            try:
                run_id, session_id, ctx = self._init_run_context(
                    attempt,
                    current_clip_url,
                    start_time,
                    session_id,
                    preferred_clip_info=preferred_clip_info,
                )
                
                # Execute per-attempt step instances.
                await self._execute_steps(steps, ctx, attempt)

                # NEW: Record topic in registry if found early (or after execution)
                clip_info = ctx.get("clip_info")
                if clip_info and clip_info.get("movie_title"):
                    topic = clip_info["movie_title"]
                    self.run_registry.update_run_topic(run_id, topic)
                    metrics = ctx.get("metrics")
                    if metrics:
                        metrics.movie_title = topic

                final_path = ctx.require("final_path")
                processing_time = time.time() - start_time

                self._record_success_metrics(run_id, ctx, attempt)

                daily_cost = self.cost_tracker.get_daily_cost()
                run_cost = self.cost_tracker.get_run_cost_summary(run_id=run_id)
                logger.info(f"Today's API cost: ${daily_cost:.4f}")
                logger.info(
                    "Run cost summary: total=$%.6f breakdown=%s"
                    % (
                        float(run_cost.get("total_cost_usd", 0.0)),
                        run_cost.get("breakdown", {}),
                    )
                )

                logger.info("\n" + "=" * 60)
                logger.success(f"Pipeline completed in {processing_time:.1f}s (Attempt {attempt})!")
                logger.success(f"Video: {final_path.name}")
                logger.info("=" * 60)

                if session_id:
                    self._maybe_cleanup(session_id=session_id)

                if ctx and ctx.get("metadata"):
                    self.alert_manager.alert_success(str(final_path), ctx.get("metadata"))

                try:
                    self.feedback.run_daily_optimization()
                except Exception as fe:
                    logger.warning(f"Feedback optimization failed (non-critical): {fe}")

                return final_path

            except Exception as e:
                last_error = e
                logger.error(f"Attempt {attempt} failed: {e}")
                self._record_failure_metrics(run_id, ctx, e)

                if session_id:
                    self._maybe_cleanup(session_id=session_id)

                current_clip_url = self._resolve_next_clip_url(
                    error=e,
                    ctx=ctx,
                    current_clip_url=current_clip_url,
                    transient_clip_failures=transient_clip_failures,
                )
                if ctx and current_clip_url and ctx.clip_url == current_clip_url:
                    preferred_clip_info = ctx.get("preferred_clip_info") or ctx.get("clip")
                else:
                    preferred_clip_info = None

                if not self.retry_policy.should_retry(attempt, e, context=current_clip_url):
                    logger.critical(f"Pipeline halted by RetryPolicy after {attempt} attempts.")
                    self.alert_manager.alert_failure(last_error, context={"clip_url": current_clip_url, "attempt": attempt})
                    raise last_error

    async def _verify_no_text(self, video_path: Path, quick: bool = False, noise_threshold: int | None = None, session_id: Optional[str] = None) -> bool:
        """Verify the final video has NO text"""
        try:
            import random
            from utils.ffmpeg_wrapper import extract_frame
            
            dur = get_video_duration(video_path)
            if dur <= 0:
                return False
            
            threshold = int(settings.final_verify_noise_threshold) if noise_threshold is None else int(noise_threshold)
            edge = max(0.01, float(settings.final_verify_min_edge_sec))
            if quick:
                n = max(3, int(settings.final_verify_quick_sample_count))
                timestamps = [random.uniform(edge, dur - edge) for _ in range(n)]
            else:
                step = settings.ocr_verify_interval if settings.ocr_verify_interval > 0 else 0.5
                max_index = int(dur / step) - 1
                timestamps = [i * step for i in range(1, max_index + 1)]
                if len(timestamps) < 5:
                    timestamps = [dur * 0.2, dur * 0.4, dur * 0.6, dur * 0.8, dur * 0.9]

            clean_count = 0
            if settings.verify_batch_extract_enabled:
                sample_count = max(1, len(timestamps))
                interval = max(0.10, min(0.80, dur / max(30, sample_count * 4)))
                ts_paths = self.ocr.extract_frames_batch(video_path, interval=interval, max_duration=dur, session_id=session_id)
                if not ts_paths:
                    logger.warning("Verification batch extraction returned no frames.")
                    return False

                # Pick nearest extracted frame for each requested timestamp.
                ordered = sorted(ts_paths, key=lambda x: x[0])
                selected: list[tuple[float, Path]] = []
                for ts in timestamps:
                    nearest = min(ordered, key=lambda item: abs(item[0] - ts))
                    selected.append((ts, nearest[1]))

                # De-duplicate by path while preserving logical timestamp order.
                unique_selected: list[tuple[float, Path]] = []
                seen = set()
                for ts, p in selected:
                    key = str(p)
                    if key in seen:
                        continue
                    seen.add(key)
                    unique_selected.append((ts, p))

                semaphore = asyncio.Semaphore(max(1, int(settings.verify_ocr_workers)))

                async def _inspect(ts: float, frame_path: Path):
                    async with semaphore:
                        text = await self.ocr.detect_text(frame_path)
                        clean_text = ''.join(c for c in text if c.isalnum())
                        return ts, text, (len(clean_text) >= threshold)

                tasks = [asyncio.create_task(_inspect(ts, frame_path)) for ts, frame_path in unique_selected]
                try:
                    for done in asyncio.as_completed(tasks):
                        ts, text, has_text = await done
                        if has_text:
                            self.last_ocr_detected_text = str(text or "")
                            logger.warning(f"Text detected at {ts:.1f}s: '{text}'")
                            for t in tasks:
                                if not t.done():
                                    t.cancel()
                            return False
                        clean_count += 1
                finally:
                    # Robust cleanup to avoid WinError 32 on Windows
                    for _, frame_path in ts_paths:
                        if frame_path.exists():
                            for _ in range(3):
                                try:
                                    frame_path.unlink()
                                    break
                                except OSError:
                                    time.sleep(0.2)
                    
                    # Cleanup session dir if empty
                    if session_id:
                        session_dir = settings.data_dir / f"ocr_{session_id}"
                        if session_dir.exists() and not list(session_dir.iterdir()):
                            try: session_dir.rmdir()
                            except Exception: pass
            else:
                for ts in timestamps:
                    # Isolated filename if session provided
                    prefix = f"verify_{session_id}_" if session_id else "verify_"
                    frame_path = settings.data_dir / f"{prefix}{random.randint(1000,9999)}.jpg"
                    extract_frame(video_path, ts, frame_path)
                    text = await self.ocr.detect_text(frame_path)
                    clean_text = ''.join(c for c in text if c.isalnum())
                    has_text = len(clean_text) >= threshold
                    if frame_path.exists():
                        frame_path.unlink()
                    if has_text:
                        self.last_ocr_detected_text = str(text or "")
                        logger.warning(f"Text detected at {ts:.1f}s: '{text}'")
                        return False
                    clean_count += 1
            self.last_ocr_detected_text = ""
            return True
        except Exception as e:
            logger.error(f"Verification error: {e}")
            return False

    def _maybe_cleanup(self, session_id: str = None) -> None:
        if settings.auto_cleanup:
            # During run, only cleanup current session's junk to avoid deleting parallel work
            self.cleanup.cleanup_temp_files(only_session=session_id)
            if settings.auto_cleanup_data_dir:
                self.cleanup.cleanup_data_dir()
            if settings.auto_cleanup_outputs:
                keep_last = max(0, int(settings.auto_cleanup_keep_last_outputs))
                self.cleanup.cleanup_old_outputs(keep_last=keep_last)

    async def shutdown(self) -> None:
        """
        Gracefully close long-lived clients to ensure process can exit cleanly.
        """
        # Prune stale FailureTracker entries accumulated across sessions.
        try:
            deleted = self.failure_tracker.cleanup_old_entries(max_age_hours=48)
            if deleted:
                logger.debug(f"FailureTracker: pruned {deleted} stale entries on shutdown")
        except Exception as e:
            logger.warning(f"FailureTracker cleanup warning: {e}")

        # Close database connections and checkpoint WAL
        try:
            logger.info("Closing database connections...")
            self.registry.checkpoint()  # Flush WAL to main DB
            self.registry.close()
            logger.success("Database connections closed")
        except Exception as e:
            logger.warning(f"Database cleanup warning: {e}")

        # Close API clients
        for component in (self.audio, self.content, self.metadata, self.semantic_dedupe):
            closer = getattr(component, "close", None)
            if closer is None:
                continue
            try:
                result = closer()
                if inspect.isawaitable(result):
                    await result
            except Exception as e:
                logger.debug(f"Shutdown close skipped for {component.__class__.__name__}: {e}")
