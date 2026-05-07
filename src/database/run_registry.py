"""
Run/step status tracking for pipeline executions.

v2: Uses shared SQLite connection pool (WAL mode) instead of opening a new
connection per call — eliminates per-call connection overhead.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Optional

from config.settings import settings
from database.connection_pool import get_pool


class RunRegistry:
    """Track pipeline run and step status in SQLite via a connection pool."""

    def __init__(self, db_path: Optional[str] = None):
        _path = Path(db_path) if db_path else settings.root_dir / "automation_registry.db"
        self.db_path = _path
        self.pool = get_pool(_path)
        self._init_db()

    def _init_db(self) -> None:
        with self.pool.acquire() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS pipeline_runs (
                    run_id TEXT PRIMARY KEY,
                    session_id TEXT,
                    started_at TEXT,
                    ended_at TEXT,
                    status TEXT,
                    clip_url TEXT,
                    topic TEXT,
                    attempt INTEGER,
                    last_error TEXT
                )
            """)

            # Migration: Add topic column if missing
            try:
                conn.execute("ALTER TABLE pipeline_runs ADD COLUMN topic TEXT")
            except Exception:
                pass  # Column already exists

            conn.execute("""
                CREATE TABLE IF NOT EXISTS pipeline_steps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT,
                    step_name TEXT,
                    status TEXT,
                    timestamp TEXT,
                    artifact_json TEXT,
                    error TEXT
                )
            """)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_pipeline_steps_run ON pipeline_steps(run_id)"
            )
            conn.commit()

    def start_run(
        self,
        run_id: str,
        session_id: str,
        clip_url: Optional[str],
        attempt: int,
    ) -> None:
        with self.pool.acquire() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO pipeline_runs "
                "(run_id, session_id, started_at, status, clip_url, attempt) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (run_id, session_id, datetime.now().isoformat(), "running", clip_url or "", attempt),
            )
            conn.commit()

    def update_run_clip(self, run_id: str, clip_url: Optional[str]) -> None:
        if not clip_url:
            return
        with self.pool.acquire() as conn:
            conn.execute(
                "UPDATE pipeline_runs SET clip_url = ? WHERE run_id = ?",
                (clip_url, run_id),
            )
            conn.commit()

    def update_run_topic(self, run_id: str, topic: Optional[str]) -> None:
        if not topic:
            return
        with self.pool.acquire() as conn:
            conn.execute(
                "UPDATE pipeline_runs SET topic = ? WHERE run_id = ?",
                (topic, run_id),
            )
            conn.commit()

    def finish_run(self, run_id: str, status: str, error: Optional[str] = None) -> None:
        with self.pool.acquire() as conn:
            conn.execute(
                "UPDATE pipeline_runs SET ended_at = ?, status = ?, last_error = ? WHERE run_id = ?",
                (datetime.now().isoformat(), status, error or "", run_id),
            )
            conn.commit()

    def log_step(
        self,
        run_id: str,
        step_name: str,
        status: str,
        artifacts: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
    ) -> None:
        try:
            artifact_json = json.dumps(artifacts or {}, default=str)
        except Exception:
            artifact_json = "{}"
        with self.pool.acquire() as conn:
            conn.execute(
                "INSERT INTO pipeline_steps "
                "(run_id, step_name, status, timestamp, artifact_json, error) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (run_id, step_name, status, datetime.now().isoformat(), artifact_json, error or ""),
            )
            conn.commit()

    def get_recent_failed_clip_urls(self, hours: int, limit: int = 200) -> set[str]:
        """Return distinct clip URLs from recent failed runs."""
        safe_hours = max(1, int(hours))
        safe_limit = max(1, int(limit))
        cutoff = (datetime.now() - timedelta(hours=safe_hours)).isoformat()
        with self.pool.acquire() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT clip_url
                FROM pipeline_runs
                WHERE status = 'failed'
                  AND clip_url IS NOT NULL
                  AND clip_url != ''
                  AND started_at >= ?
                ORDER BY started_at DESC
                LIMIT ?
                """,
                (cutoff, safe_limit),
            ).fetchall()
        return {row[0] for row in rows if row and row[0]}

    def get_recent_failed_topics(self, hours: int, limit: int = 50) -> set[str]:
        """Return distinct topics (movie titles) from recent failed runs."""
        safe_hours = max(1, int(hours))
        safe_limit = max(1, int(limit))
        cutoff = (datetime.now() - timedelta(hours=safe_hours)).isoformat()
        with self.pool.acquire() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT topic
                FROM pipeline_runs
                WHERE status = 'failed'
                  AND topic IS NOT NULL
                  AND topic != ''
                  AND started_at >= ?
                ORDER BY started_at DESC
                LIMIT ?
                """,
                (cutoff, safe_limit),
            ).fetchall()
        return {row[0] for row in rows if row and row[0]}
