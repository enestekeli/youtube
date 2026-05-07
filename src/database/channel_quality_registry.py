"""
Channel-level quality tracking and dynamic selection weighting.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from typing import Dict, Optional

from config.settings import settings


class ChannelQualityRegistry:
    """Stores channel quality stats and computes dynamic selection weights."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or str(settings.root_dir / "automation_registry.db")
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS channel_quality (
                    channel_url TEXT PRIMARY KEY,
                    attempts INTEGER DEFAULT 0,
                    successes INTEGER DEFAULT 0,
                    download_fails INTEGER DEFAULT 0,
                    ocr_fails INTEGER DEFAULT 0,
                    duplicate_fails INTEGER DEFAULT 0,
                    final_ocr_verified_successes INTEGER DEFAULT 0,
                    blacklisted_until TEXT DEFAULT '',
                    updated_at TEXT
                )
                """
            )
            conn.commit()

    def _ensure_row(self, conn: sqlite3.Connection, channel_url: str) -> None:
        conn.execute(
            """
            INSERT OR IGNORE INTO channel_quality
            (channel_url, updated_at) VALUES (?, ?)
            """,
            (channel_url, datetime.now().isoformat()),
        )

    def _increment(self, channel_url: str, field: str, amount: int = 1) -> None:
        with sqlite3.connect(self.db_path) as conn:
            self._ensure_row(conn, channel_url)
            conn.execute(
                f"""
                UPDATE channel_quality
                SET {field} = {field} + ?, updated_at = ?
                WHERE channel_url = ?
                """,
                (max(0, int(amount)), datetime.now().isoformat(), channel_url),
            )
            conn.commit()

    def log_attempt(self, channel_url: str) -> None:
        self._increment(channel_url, "attempts", 1)

    def log_download_fail(self, channel_url: str) -> None:
        self._increment(channel_url, "download_fails", 1)

    def log_ocr_fail(self, channel_url: str) -> None:
        self._increment(channel_url, "ocr_fails", 1)

    def log_duplicate_fail(self, channel_url: str) -> None:
        self._increment(channel_url, "duplicate_fails", 1)

    def log_success(self, channel_url: str, final_ocr_verified: bool) -> None:
        with sqlite3.connect(self.db_path) as conn:
            self._ensure_row(conn, channel_url)
            conn.execute(
                """
                UPDATE channel_quality
                SET successes = successes + 1,
                    final_ocr_verified_successes = final_ocr_verified_successes + ?,
                    updated_at = ?
                WHERE channel_url = ?
                """,
                (1 if final_ocr_verified else 0, datetime.now().isoformat(), channel_url),
            )
            conn.commit()

    def get_stats(self, channel_url: str) -> Dict[str, float]:
        with sqlite3.connect(self.db_path) as conn:
            cur = conn.execute(
                """
                SELECT attempts, successes, download_fails, ocr_fails,
                       duplicate_fails, final_ocr_verified_successes, blacklisted_until
                FROM channel_quality
                WHERE channel_url = ?
                """,
                (channel_url,),
            )
            row = cur.fetchone()

        if not row:
            return {
                "attempts": 0,
                "successes": 0,
                "download_fails": 0,
                "ocr_fails": 0,
                "duplicate_fails": 0,
                "final_ocr_verified_successes": 0,
                "blacklisted_until": "",
            }

        return {
            "attempts": float(row[0] or 0),
            "successes": float(row[1] or 0),
            "download_fails": float(row[2] or 0),
            "ocr_fails": float(row[3] or 0),
            "duplicate_fails": float(row[4] or 0),
            "final_ocr_verified_successes": float(row[5] or 0),
            "blacklisted_until": row[6] or "",
        }

    def _is_blacklisted_now(self, stats: Dict[str, float]) -> bool:
        until_raw = (stats.get("blacklisted_until") or "").strip()
        if not until_raw:
            return False
        try:
            until_dt = datetime.fromisoformat(until_raw)
        except Exception:
            return False
        return datetime.now() < until_dt

    @staticmethod
    def _compute_score(stats: Dict[str, float]) -> float:
        attempts = max(1.0, float(stats.get("attempts", 0.0)))
        download_fail_rate = float(stats.get("download_fails", 0.0)) / attempts
        ocr_fail_rate = float(stats.get("ocr_fails", 0.0)) / attempts
        duplicate_rate = float(stats.get("duplicate_fails", 0.0)) / attempts
        verified_rate = float(stats.get("final_ocr_verified_successes", 0.0)) / attempts

        score = float(settings.clip_channel_score_base)
        score -= float(settings.clip_channel_score_download_fail_weight) * download_fail_rate
        score -= float(settings.clip_channel_score_ocr_fail_weight) * ocr_fail_rate
        score -= float(settings.clip_channel_score_duplicate_fail_weight) * duplicate_rate
        score += float(settings.clip_channel_score_verified_bonus_weight) * verified_rate
        return max(float(settings.clip_channel_score_min), min(float(settings.clip_channel_score_max), score))

    def _set_blacklist(self, channel_url: str, hours: int) -> None:
        until = datetime.now() + timedelta(hours=max(1, int(hours)))
        with sqlite3.connect(self.db_path) as conn:
            self._ensure_row(conn, channel_url)
            conn.execute(
                """
                UPDATE channel_quality
                SET blacklisted_until = ?, updated_at = ?
                WHERE channel_url = ?
                """,
                (until.isoformat(), datetime.now().isoformat(), channel_url),
            )
            conn.commit()

    def get_selection_adjustment(self, channel_url: str, base_weight: float) -> Dict[str, float | bool]:
        """
        Compute runtime channel weight adjustment.

        Returns:
            {
                "quality_score": float,
                "effective_weight": float,
                "blacklisted": bool
            }
        """
        stats = self.get_stats(channel_url)
        attempts = float(stats.get("attempts", 0.0))
        min_samples = max(1, int(settings.clip_channel_quality_min_samples))
        score = self._compute_score(stats)
        # Temporary blacklist is disabled by policy:
        # channels are only deprioritized, never hard-blocked.

        effective = max(float(settings.clip_selector_min_weight_fallback), float(base_weight))
        if attempts >= min_samples:
            if score <= float(settings.clip_channel_deprioritize_threshold):
                effective *= max(
                    float(settings.clip_channel_deprioritize_min_multiplier),
                    float(settings.clip_channel_deprioritize_multiplier),
                )

        effective = max(float(settings.clip_channel_min_effective_weight), effective)
        return {
            "quality_score": score,
            "effective_weight": effective,
            "blacklisted": False,
        }
