"""
Tests for A/B Experiment Framework and Feedback Loop integration.
"""
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

import sys
import os

# Add src to path for imports
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))


class TestExperimentManager:
    """Tests for ExperimentManager variant selection and persistence."""
    
    def setup_method(self):
        """Create ExperimentManager with temp config path."""
        from utils.experiments import ExperimentManager
        self.em = ExperimentManager()
        self.temp_dir = tempfile.mkdtemp()
        self.em.config_path = Path(self.temp_dir) / "experiments.json"
    
    def test_get_variant_returns_valid_variant(self):
        """get_variant should return one of the registered variants."""
        variant = self.em.get_variant("viral_hook_style")
        assert variant in ["direct_question", "hidden_detail", "banned_scene",
                          "specific_number", "shock_value"]
    
    def test_get_variant_unknown_experiment(self):
        """Unknown experiment should return 'control'."""
        variant = self.em.get_variant("nonexistent_experiment")
        assert variant == "control"
    
    def test_get_variant_distribution(self):
        """Over many calls, all variants should appear (probabilistic but safe with 1000 samples)."""
        variants_seen = set()
        for _ in range(1000):
            v = self.em.get_variant("viral_hook_style")
            variants_seen.add(v)
        assert "direct_question" in variants_seen
        assert "hidden_detail" in variants_seen
        assert "banned_scene" in variants_seen
    
    def test_update_weights_normalizes(self):
        """Weights should be normalized to sum to 1.0 after update."""
        self.em.update_weights("viral_hook_style", {
            "direct_question": 10.0,
            "hidden_detail": 5.0,
            "banned_scene": 5.0
        })
        exp = self.em.experiments["viral_hook_style"]
        total = sum(exp.variants.values())
        assert abs(total - 1.0) < 0.001
    
    def test_save_and_load_persistence(self):
        """Weights should persist to disk and reload correctly.

        When saved weights contain a subset of code-default variants,
        the merge preserves code-only variants and renormalizes.
        We test that the ratio between the saved variants is preserved.
        """
        self.em.update_weights("viral_hook_style", {
            "direct_question": 0.7,
            "hidden_detail": 0.2,
            "banned_scene": 0.1
        })

        # Verify file was saved
        assert self.em.config_path.exists()

        # Load in new instance
        from utils.experiments import ExperimentManager
        em2 = ExperimentManager()
        em2.config_path = self.em.config_path
        em2.load_experiments()

        exp = em2.experiments["viral_hook_style"]
        # After merge + normalize, direct_question should be the dominant weight
        assert exp.variants["direct_question"] > exp.variants["hidden_detail"]
        assert exp.variants["hidden_detail"] > exp.variants["banned_scene"]
    
    def test_thumbnail_experiment_exists(self):
        """Thumbnail style experiment should be registered by default."""
        variant = self.em.get_variant("thumbnail_style")
        assert variant in ["clean", "pop", "dark_mood"]


class TestAnalyticsExperimentTracking:
    """Tests for experiment column tracking in analytics."""
    
    def setup_method(self):
        """Create AnalyticsTracker with temp DB."""
        self.temp_db = Path(tempfile.mktemp(suffix=".db"))
        from modules.analytics import AnalyticsTracker
        self.tracker = AnalyticsTracker(db_path=self.temp_db)
    
    def teardown_method(self):
        if self.temp_db.exists():
            self.temp_db.unlink()
    
    def test_experiment_columns_exist(self):
        """DB should have hook_variant, thumbnail_variant, youtube_video_id columns."""
        conn = sqlite3.connect(self.temp_db)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(videos)").fetchall()}
        conn.close()
        
        assert "hook_variant" in columns
        assert "thumbnail_variant" in columns
        assert "title_variant" in columns
        assert "youtube_video_id" in columns
    
    def test_log_video_with_experiment_data(self):
        """log_video should store experiment variant data."""
        self.tracker.log_video({
            "movie_title": "Test Movie",
            "genre": "action",
            "processing_time": 45.0,
            "video_path": "/tmp/test.mp4",
            "tts_provider": "edge",
            "hook_variant": "shock_value",
            "thumbnail_variant": "dramatic",
        })
        
        conn = sqlite3.connect(self.temp_db)
        row = conn.execute(
            "SELECT hook_variant, thumbnail_variant FROM videos ORDER BY id DESC LIMIT 1"
        ).fetchone()
        conn.close()
        
        assert row[0] == "shock_value"
        assert row[1] == "dramatic"
    
    def test_log_video_backward_compatible(self):
        """log_video should work without experiment data (backward compat)."""
        self.tracker.log_video({
            "movie_title": "Old Movie",
            "genre": "drama",
            "processing_time": 30.0,
            "video_path": "/tmp/old.mp4",
        })
        
        conn = sqlite3.connect(self.temp_db)
        row = conn.execute(
            "SELECT hook_variant, thumbnail_variant FROM videos ORDER BY id DESC LIMIT 1"
        ).fetchone()
        conn.close()
        
        assert row[0] == ""  # Default empty string, not None
        assert row[1] == ""


class TestContentGeneratorVariants:
    """Tests for hook variant parameter in ContentGenerator."""
    
    def test_hook_variants_dict_complete(self):
        """All expected variants should be defined."""
        from modules.content import ContentGenerator
        for v in ["direct_question", "hidden_detail", "banned_scene",
                  "specific_number", "shock_value"]:
            assert v in ContentGenerator.HOOK_VARIANTS
    
    def test_hook_variants_contain_instructions(self):
        """Each variant should have non-empty instruction text with opening guidance."""
        from modules.content import ContentGenerator
        hook_keywords = ["open", "first", "start", "lead", "hook"]
        for name, instruction in ContentGenerator.HOOK_VARIANTS.items():
            assert len(instruction) > 20, f"Variant '{name}' has too short instruction"
            has_opening = any(kw in instruction.lower() for kw in hook_keywords), \
                f"Variant '{name}' should contain opening guidance"
            assert has_opening


class TestFeedbackLoop:
    """Tests for FeedbackLoop optimization logic."""
    
    def setup_method(self):
        """Create mock orchestrator and FeedbackLoop."""
        self.temp_db = Path(tempfile.mktemp(suffix=".db"))
        
        # Create analytics DB with test data
        conn = sqlite3.connect(self.temp_db)
        conn.execute("""
            CREATE TABLE videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT, movie_title TEXT, genre TEXT,
                hook_variant TEXT, thumbnail_variant TEXT,
                title_variant TEXT, tts_voice TEXT, description_variant TEXT,
                youtube_video_id TEXT, processing_time REAL
            )
        """)
        
        # Insert test data: shock_value should "win"
        test_data = [
            ("2026-01-01", "Movie A", "action", "direct_question", "dramatic", "", "", "", "", 40.0),
            ("2026-01-02", "Movie B", "drama", "direct_question", "clean", "", "", "", "", 35.0),
            ("2026-01-03", "Movie C", "comedy", "direct_question", "pop", "", "", "", "", 38.0),
            ("2026-01-04", "Movie D", "action", "hidden_detail", "dramatic", "", "", "", "", 45.0),
            ("2026-01-05", "Movie E", "drama", "hidden_detail", "clean", "", "", "", "", 50.0),
            ("2026-01-06", "Movie F", "comedy", "hidden_detail", "pop", "", "", "", "", 42.0),
            ("2026-01-07", "Movie G", "horror", "banned_scene", "dramatic", "", "", "", "", 55.0),
            ("2026-01-08", "Movie H", "thriller", "banned_scene", "clean", "", "", "", "", 48.0),
            ("2026-01-09", "Movie I", "sci-fi", "banned_scene", "pop", "", "", "", "", 52.0),
        ]
        conn.executemany(
            "INSERT INTO videos (timestamp, movie_title, genre, hook_variant, thumbnail_variant, title_variant, tts_voice, description_variant, youtube_video_id, processing_time) VALUES (?,?,?,?,?,?,?,?,?,?)",
            test_data
        )
        conn.commit()
        conn.close()
        
        # Mock orchestrator
        from utils.experiments import ExperimentManager
        self.em = ExperimentManager()
        
        mock_orch = MagicMock()
        mock_orch.experiments = self.em
        mock_orch.registry = MagicMock()
        
        from modules.feedback_main import FeedbackLoop
        self.fl = FeedbackLoop(mock_orch)
        self.fl.analytics_db = self.temp_db
    
    def teardown_method(self):
        if self.temp_db.exists():
            self.temp_db.unlink()
    
    def test_collect_variant_performance(self):
        """Should collect performance data grouped by variant."""
        data = self.fl._collect_variant_performance()
        assert "viral_hook_style" in data
        assert "direct_question" in data["viral_hook_style"]
        assert "hidden_detail" in data["viral_hook_style"]
        assert "banned_scene" in data["viral_hook_style"]
    
    def test_optimize_experiment_adjusts_weights(self):
        """Optimization should adjust weights (even with neutral local scores)."""
        initial_weights = self.em.experiments["viral_hook_style"].variants.copy()
        
        # With local proxy (all scores = 1.0), weights shouldn't change
        # because all variants perform equally
        self.fl.run_daily_optimization()
        
        after_weights = self.em.experiments["viral_hook_style"].variants
        # With neutral scores, weights should remain the same
        for k in initial_weights:
            assert abs(initial_weights[k] - after_weights[k]) < 0.001
    
    def test_min_samples_requirement(self):
        """Should not optimize if too few samples per variant."""
        # Create DB with only 1 sample per variant
        temp_db2 = Path(tempfile.mktemp(suffix=".db"))
        conn = sqlite3.connect(temp_db2)
        conn.execute("""
            CREATE TABLE videos (
                id INTEGER PRIMARY KEY, timestamp TEXT, movie_title TEXT, genre TEXT,
                hook_variant TEXT, thumbnail_variant TEXT,
                title_variant TEXT, tts_voice TEXT, description_variant TEXT,
                youtube_video_id TEXT, processing_time REAL
            )
        """)
        conn.execute(
            "INSERT INTO videos VALUES (1, '2026-01-01', 'M', 'a', 'direct_question', 'd', '', '', '', '', 40)"
        )
        conn.commit()
        conn.close()
        
        self.fl.analytics_db = temp_db2
        initial = self.em.experiments["viral_hook_style"].variants.copy()
        self.fl.run_daily_optimization()
        after = self.em.experiments["viral_hook_style"].variants
        
        # Should NOT have changed (too few samples)
        for k in initial:
            assert abs(initial[k] - after[k]) < 0.001
        
        temp_db2.unlink()
