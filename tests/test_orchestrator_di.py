"""
Tests for dependency injection support in ShortsOrchestrator.
"""
import os
import sys
from unittest.mock import MagicMock

# Add src to path for imports
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.modules.setdefault("edge_tts", MagicMock())

from orchestrator import ShortsOrchestrator


class TestOrchestratorDependencyInjection:
    def test_constructor_uses_injected_dependencies(self):
        tmdb = object()
        content = object()
        audio = object()
        subtitle = object()
        ocr = object()
        video = object()
        metadata = object()
        thumbnail = object()
        analytics = object()
        cleanup = object()
        failure_tracker = object()
        retry_policy = object()
        clip_policy = object()
        registry = object()
        run_registry = object()
        channel_quality_registry = object()
        semantic_dedupe = object()
        experiments = object()
        feedback = object()
        alert_manager = object()
        observability = object()
        metrics_collector = object()
        cost_tracker = object()
        youtube_uploader = object()
        instagram_uploader = object()
        tiktok_uploader = object()
        facebook_uploader = object()
        upload_registry = object()

        orch = ShortsOrchestrator(
            tmdb=tmdb,
            content=content,
            audio=audio,
            subtitle=subtitle,
            ocr=ocr,
            video=video,
            metadata=metadata,
            thumbnail=thumbnail,
            analytics=analytics,
            cleanup=cleanup,
            failure_tracker=failure_tracker,
            retry_policy=retry_policy,
            clip_policy=clip_policy,
            registry=registry,
            run_registry=run_registry,
            channel_quality_registry=channel_quality_registry,
            semantic_dedupe=semantic_dedupe,
            experiments=experiments,
            feedback=feedback,
            alert_manager=alert_manager,
            observability=observability,
            metrics_collector=metrics_collector,
            cost_tracker=cost_tracker,
            youtube_uploader=youtube_uploader,
            instagram_uploader=instagram_uploader,
            tiktok_uploader=tiktok_uploader,
            facebook_uploader=facebook_uploader,
            upload_registry=upload_registry,
        )

        assert orch.tmdb is tmdb
        assert orch.content is content
        assert orch.audio is audio
        assert orch.subtitle is subtitle
        assert orch.ocr is ocr
        assert orch.video is video
        assert orch.metadata is metadata
        assert orch.thumbnail is thumbnail
        assert orch.analytics is analytics
        assert orch.cleanup is cleanup
        assert orch.failure_tracker is failure_tracker
        assert orch.retry_policy is retry_policy
        assert orch.clip_policy is clip_policy
        assert orch.registry is registry
        assert orch.run_registry is run_registry
        assert orch.channel_quality_registry is channel_quality_registry
        assert orch.semantic_dedupe is semantic_dedupe
        assert orch.experiments is experiments
        assert orch.feedback is feedback
        assert orch.alert_manager is alert_manager
        assert orch.observability is observability
        assert orch.metrics_collector is metrics_collector
        assert orch.cost_tracker is cost_tracker
        assert orch.youtube_uploader is youtube_uploader
        assert orch.instagram_uploader is instagram_uploader
        assert orch.tiktok_uploader is tiktok_uploader
        assert orch.facebook_uploader is facebook_uploader
        assert orch.upload_registry is upload_registry
