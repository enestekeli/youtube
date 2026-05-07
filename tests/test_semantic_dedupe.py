"""
Unit tests for SemanticDeduper — cosine similarity, TTL cleanup, and hash logic.
Network/API calls are mocked so these run offline.
"""

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import json
import math
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timedelta


# ---------------------------------------------------------------------------
# _cosine helper — pure math, no DB/API needed
# ---------------------------------------------------------------------------

def _cosine(a, b):
    """Local copy of the static cosine to test the formula in isolation."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    denom = na * nb
    return dot / denom if denom else 0.0


class TestCosine:
    def test_identical_vectors_return_one(self):
        v = [1.0, 0.5, -0.3]
        assert abs(_cosine(v, v) - 1.0) < 1e-9

    def test_orthogonal_vectors_return_zero(self):
        assert abs(_cosine([1.0, 0.0], [0.0, 1.0])) < 1e-9

    def test_opposite_vectors_return_minus_one(self):
        assert abs(_cosine([1.0, 0.0], [-1.0, 0.0]) - (-1.0)) < 1e-9

    def test_empty_vector_returns_zero(self):
        assert _cosine([], [1.0, 2.0]) == 0.0
        assert _cosine([1.0, 2.0], []) == 0.0

    def test_length_mismatch_returns_zero(self):
        assert _cosine([1.0, 2.0], [1.0]) == 0.0

    def test_zero_vector_returns_zero(self):
        assert _cosine([0.0, 0.0], [0.0, 0.0]) == 0.0

    def test_similar_vectors_above_threshold(self):
        v1 = [1.0, 0.9, 0.8]
        v2 = [1.0, 0.85, 0.75]
        sim = _cosine(v1, v2)
        assert sim > 0.99  # very similar


# ---------------------------------------------------------------------------
# SemanticDeduper._cosine (uses the class method)
# ---------------------------------------------------------------------------

def _make_deduper(tmp_path):
    """Create a SemanticDeduper with a temp DB, patching OpenAI + settings."""
    db = str(tmp_path / "test.db")

    # Minimal settings mock
    mock_settings = MagicMock()
    mock_settings.semantic_dedupe_enabled = True
    mock_settings.openai_api_key = "sk-test"
    mock_settings.semantic_dedupe_model = "text-embedding-3-small"
    mock_settings.semantic_dedupe_threshold = 0.85
    mock_settings.semantic_dedupe_max_samples = 100
    mock_settings.semantic_dedupe_ttl_days = 30
    mock_settings.root_dir = tmp_path
    mock_settings.sqlite_pool_size_default = 3
    mock_settings.sqlite_pool_timeout_sec = 5.0
    mock_settings.sqlite_pool_enable_wal = False
    mock_settings.sqlite_cache_size_kb = 2000
    mock_settings.sqlite_mmap_size_bytes = 0

    with patch("utils.semantic_dedupe.settings", mock_settings), \
         patch("database.connection_pool.settings", mock_settings):
        from utils.semantic_dedupe import SemanticDeduper
        return SemanticDeduper(db_path=db)


class TestSemanticDeduper:
    def test_cosine_via_class_method(self, tmp_path):
        from utils.semantic_dedupe import SemanticDeduper
        cos = SemanticDeduper._cosine
        assert abs(cos([1.0, 0.0], [1.0, 0.0]) - 1.0) < 1e-9
        assert abs(cos([1.0, 0.0], [0.0, 1.0])) < 1e-9

    def test_hash_text_stable(self, tmp_path):
        from utils.semantic_dedupe import SemanticDeduper
        h1 = SemanticDeduper._hash_text("Hello World")
        h2 = SemanticDeduper._hash_text("hello world")
        assert h1 == h2  # case-insensitive

    def test_cleanup_old_embeddings(self, tmp_path):
        """Cleanup must delete rows older than TTL."""
        import sqlite3
        from pathlib import Path

        mock_settings = MagicMock()
        mock_settings.semantic_dedupe_enabled = True
        mock_settings.openai_api_key = "sk-test"
        mock_settings.semantic_dedupe_model = "text-embedding-3-small"
        mock_settings.semantic_dedupe_threshold = 0.85
        mock_settings.semantic_dedupe_max_samples = 100
        mock_settings.semantic_dedupe_ttl_days = 999   # don't clean on init
        mock_settings.root_dir = tmp_path
        mock_settings.sqlite_pool_size_default = 3
        mock_settings.sqlite_pool_timeout_sec = 5.0
        mock_settings.sqlite_pool_enable_wal = False
        mock_settings.sqlite_cache_size_kb = 2000
        mock_settings.sqlite_mmap_size_bytes = 0

        db = str(tmp_path / "test2.db")

        with patch("utils.semantic_dedupe.settings", mock_settings), \
             patch("database.connection_pool.settings", mock_settings):
            from utils.semantic_dedupe import SemanticDeduper
            deduper = SemanticDeduper(db_path=db)

            old_ts = (datetime.now() - timedelta(days=40)).isoformat()
            new_ts = datetime.now().isoformat()

            with sqlite3.connect(db) as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO content_embeddings "
                    "(content_hash, embedding, created_at) VALUES (?, ?, ?)",
                    ("old_hash", json.dumps([0.1, 0.2]), old_ts),
                )
                conn.execute(
                    "INSERT OR REPLACE INTO content_embeddings "
                    "(content_hash, embedding, created_at) VALUES (?, ?, ?)",
                    ("new_hash", json.dumps([0.3, 0.4]), new_ts),
                )
                conn.commit()

            deleted = deduper.cleanup_old_embeddings(days=30)
            assert deleted == 1

            with sqlite3.connect(db) as conn:
                rows = conn.execute("SELECT content_hash FROM content_embeddings").fetchall()
            hashes = {r[0] for r in rows}
            assert "old_hash" not in hashes
            assert "new_hash" in hashes
