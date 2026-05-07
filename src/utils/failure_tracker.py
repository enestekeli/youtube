"""
Failure Taxonomy and Tracking for the automation pipeline.
Prevents infinite loops and CPU waste on problematic content.

v2: SQLite-backed persistence — failure history survives process restarts.
"""

from collections import Counter
from datetime import datetime, timedelta
from typing import Dict
import sqlite3

from loguru import logger


class FailureTracker:
    """Tracks failures across the pipeline to prevent infinite retries of dead ends.

    Failures are persisted to SQLite so a restarted process does not re-attempt
    known-bad clips or sources without decay.
    """

    _TABLE_DDL = """
        CREATE TABLE IF NOT EXISTS failure_counts (
            failure_key  TEXT PRIMARY KEY,
            count        INTEGER NOT NULL DEFAULT 0,
            last_seen    TEXT NOT NULL
        )
    """

    def __init__(
        self,
        failure_limit: int = 3,
        db_path: str | None = None,
        load_max_age_hours: int = 24,
    ):
        self.failure_limit = failure_limit
        self._load_max_age_hours = load_max_age_hours

        # In-memory mirror for fast lookups
        self._counts: Counter[str] = Counter()

        # Resolve DB path (fallback to cwd if settings unavailable)
        if db_path is None:
            try:
                from config.settings import settings
                db_path = str(settings.root_dir / "automation_registry.db")
            except Exception:
                db_path = "automation_registry.db"
        self._db_path = db_path

        self._init_db()
        self._load_from_db()

    # ------------------------------------------------------------------
    # DB internals
    # ------------------------------------------------------------------

    def _init_db(self) -> None:
        """Create the failure_counts table if it doesn't exist."""
        try:
            with sqlite3.connect(self._db_path) as conn:
                conn.execute(self._TABLE_DDL)
                conn.commit()
        except Exception as e:
            logger.warning(f"FailureTracker: could not initialize DB: {e}")

    def _load_from_db(self) -> None:
        """Load recent failure counts from DB into the in-memory counter on startup."""
        cutoff = (datetime.now() - timedelta(hours=self._load_max_age_hours)).isoformat()
        try:
            with sqlite3.connect(self._db_path) as conn:
                rows = conn.execute(
                    "SELECT failure_key, count FROM failure_counts WHERE last_seen >= ?",
                    (cutoff,),
                ).fetchall()
            for key, count in rows:
                self._counts[key] = int(count)
            if rows:
                logger.debug(f"FailureTracker: loaded {len(rows)} persisted entries from DB")
        except Exception as e:
            logger.warning(f"FailureTracker: could not load from DB (running in-memory only): {e}")

    def _persist(self, key: str, count: int) -> None:
        """Upsert a single failure key to SQLite."""
        try:
            with sqlite3.connect(self._db_path) as conn:
                conn.execute(
                    """
                    INSERT INTO failure_counts (failure_key, count, last_seen)
                    VALUES (?, ?, ?)
                    ON CONFLICT(failure_key) DO UPDATE
                        SET count    = excluded.count,
                            last_seen = excluded.last_seen
                    """,
                    (key, count, datetime.now().isoformat()),
                )
                conn.commit()
        except Exception as e:
            logger.warning(f"FailureTracker: could not persist failure '{key}': {e}")

    def cleanup_old_entries(self, max_age_hours: int = 48) -> int:
        """Delete entries older than *max_age_hours*. Returns the number of rows deleted."""
        cutoff = (datetime.now() - timedelta(hours=max_age_hours)).isoformat()
        try:
            with sqlite3.connect(self._db_path) as conn:
                cursor = conn.execute(
                    "DELETE FROM failure_counts WHERE last_seen < ?",
                    (cutoff,),
                )
                conn.commit()
                deleted = cursor.rowcount
            if deleted:
                logger.debug(f"FailureTracker: pruned {deleted} stale failure entries")
            return deleted
        except Exception as e:
            logger.warning(f"FailureTracker: cleanup failed: {e}")
            return 0

    # ------------------------------------------------------------------
    # Public API  (unchanged call signatures)
    # ------------------------------------------------------------------

    def log_failure(self, identifier: str, failure_type: str) -> int:
        """Log a failure and return the current count for that identifier+type."""
        key = f"{identifier}:{failure_type}"
        self._counts[key] += 1
        count = self._counts[key]
        self._persist(key, count)
        logger.warning(
            f"Failure detected [{failure_type}] for {identifier}. "
            f"Count: {count}/{self.failure_limit}"
        )
        return count

    def is_exhausted(self, identifier: str, failure_type: str) -> bool:
        """Return True when the failure count has reached *failure_limit*."""
        key = f"{identifier}:{failure_type}"
        return self._counts[key] >= self.failure_limit

    def get_count(self, identifier: str, failure_type: str) -> int:
        """Current failure count for an identifier+type pair."""
        key = f"{identifier}:{failure_type}"
        return int(self._counts[key])

    def has_any_failure(self, identifier: str, failure_types: list[str]) -> bool:
        """True if *identifier* has at least one failure in any of the given types."""
        return any(self.get_count(identifier, ft) > 0 for ft in failure_types)

    def get_stats(self) -> Dict[str, int]:
        """Return a snapshot of all in-memory failure counts."""
        return dict(self._counts)


# ---------------------------------------------------------------------------
# Failure Type Constants
# ---------------------------------------------------------------------------

class FailureType:
    CLIP_UNAVAILABLE = "CLIP_UNAVAILABLE"
    OCR_DIRTY = "OCR_DIRTY"
    API_ERROR = "API_ERROR"
    METADATA_MISSING = "METADATA_MISSING"
    RENDER_ERROR = "RENDER_ERROR"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    DUPLICATE_VISUAL = "DUPLICATE_VISUAL"
