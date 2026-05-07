"""
Unit tests for FailureTracker (SQLite-backed persistence).
"""

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest
from utils.failure_tracker import FailureTracker, FailureType


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def tracker(tmp_path):
    """Fresh FailureTracker backed by a temporary SQLite file."""
    db = str(tmp_path / "failures.db")
    return FailureTracker(failure_limit=3, db_path=db)


# ---------------------------------------------------------------------------
# Basic counting
# ---------------------------------------------------------------------------

def test_initial_count_is_zero(tracker):
    assert tracker.get_count("clip_abc", FailureType.OCR_DIRTY) == 0


def test_log_failure_increments_count(tracker):
    count = tracker.log_failure("clip_abc", FailureType.OCR_DIRTY)
    assert count == 1
    assert tracker.get_count("clip_abc", FailureType.OCR_DIRTY) == 1


def test_multiple_failures_accumulate(tracker):
    tracker.log_failure("clip_abc", FailureType.OCR_DIRTY)
    tracker.log_failure("clip_abc", FailureType.OCR_DIRTY)
    count = tracker.log_failure("clip_abc", FailureType.OCR_DIRTY)
    assert count == 3


def test_different_types_are_independent(tracker):
    tracker.log_failure("clip_abc", FailureType.OCR_DIRTY)
    tracker.log_failure("clip_abc", FailureType.CLIP_UNAVAILABLE)

    assert tracker.get_count("clip_abc", FailureType.OCR_DIRTY) == 1
    assert tracker.get_count("clip_abc", FailureType.CLIP_UNAVAILABLE) == 1


def test_different_identifiers_are_independent(tracker):
    tracker.log_failure("clip_aaa", FailureType.API_ERROR)
    tracker.log_failure("clip_bbb", FailureType.API_ERROR)

    assert tracker.get_count("clip_aaa", FailureType.API_ERROR) == 1
    assert tracker.get_count("clip_bbb", FailureType.API_ERROR) == 1


# ---------------------------------------------------------------------------
# Exhaustion / limits
# ---------------------------------------------------------------------------

def test_is_exhausted_false_before_limit(tracker):
    tracker.log_failure("clip_abc", FailureType.RENDER_ERROR)
    tracker.log_failure("clip_abc", FailureType.RENDER_ERROR)
    assert tracker.is_exhausted("clip_abc", FailureType.RENDER_ERROR) is False


def test_is_exhausted_true_at_limit(tracker):
    for _ in range(3):
        tracker.log_failure("clip_abc", FailureType.RENDER_ERROR)
    assert tracker.is_exhausted("clip_abc", FailureType.RENDER_ERROR) is True


def test_has_any_failure_true(tracker):
    tracker.log_failure("clip_abc", FailureType.OCR_DIRTY)
    assert tracker.has_any_failure(
        "clip_abc", [FailureType.CLIP_UNAVAILABLE, FailureType.OCR_DIRTY]
    ) is True


def test_has_any_failure_false_when_no_failures(tracker):
    assert tracker.has_any_failure(
        "clip_abc", [FailureType.CLIP_UNAVAILABLE, FailureType.OCR_DIRTY]
    ) is False


# ---------------------------------------------------------------------------
# Persistence — survives restart
# ---------------------------------------------------------------------------

def test_failures_persist_across_instances(tmp_path):
    db = str(tmp_path / "failures.db")

    t1 = FailureTracker(failure_limit=3, db_path=db)
    t1.log_failure("clip_xyz", FailureType.VALIDATION_FAILED)
    t1.log_failure("clip_xyz", FailureType.VALIDATION_FAILED)

    # Simulate process restart — new instance, same DB
    t2 = FailureTracker(failure_limit=3, db_path=db)
    assert t2.get_count("clip_xyz", FailureType.VALIDATION_FAILED) == 2
    assert t2.is_exhausted("clip_xyz", FailureType.VALIDATION_FAILED) is False


def test_exhausted_state_survives_restart(tmp_path):
    db = str(tmp_path / "failures.db")

    t1 = FailureTracker(failure_limit=2, db_path=db)
    t1.log_failure("clip_xyz", FailureType.OCR_DIRTY)
    t1.log_failure("clip_xyz", FailureType.OCR_DIRTY)

    t2 = FailureTracker(failure_limit=2, db_path=db)
    assert t2.is_exhausted("clip_xyz", FailureType.OCR_DIRTY) is True


# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------

def test_cleanup_removes_old_entries(tmp_path):
    import sqlite3
    from datetime import datetime, timedelta

    db = str(tmp_path / "failures.db")
    t = FailureTracker(failure_limit=3, db_path=db)

    # Manually insert an old entry
    old_ts = (datetime.now() - timedelta(hours=100)).isoformat()
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO failure_counts (failure_key, count, last_seen) VALUES (?, ?, ?)",
            ("stale_clip:OCR_DIRTY", 2, old_ts),
        )
        conn.commit()

    deleted = t.cleanup_old_entries(max_age_hours=48)
    assert deleted >= 1

    # Fresh instance should not load the stale entry
    t2 = FailureTracker(failure_limit=3, db_path=db)
    assert t2.get_count("stale_clip", FailureType.OCR_DIRTY) == 0


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------

def test_get_stats_returns_all_counts(tracker):
    tracker.log_failure("clip_a", FailureType.OCR_DIRTY)
    tracker.log_failure("clip_b", FailureType.API_ERROR)
    stats = tracker.get_stats()
    assert stats["clip_a:OCR_DIRTY"] == 1
    assert stats["clip_b:API_ERROR"] == 1
