"""
Upload registry for tracking multi-platform video uploads.

Features:
- Thread-safe connection pooling
- WAL mode for concurrent access
- Platform-specific upload tracking
- Upload status monitoring
"""

import json
from typing import Optional, Dict, List
from pathlib import Path
from datetime import datetime, timedelta
from loguru import logger

from config.settings import settings
from database.connection_pool import get_pool


class UploadRegistry:
    """SQLite-based registry for upload tracking with connection pooling."""

    def __init__(self, db_path: Optional[Path] = None):
        if db_path is None:
            db_path = settings.root_dir / "automation_registry.db"

        self.db_path = db_path
        self.pool = get_pool(db_path, pool_size=int(settings.sqlite_pool_size_default))
        self._init_db()

    def _init_db(self):
        """Initialize upload registry table with optimized schema."""
        with self.pool.acquire() as conn:
            cursor = conn.cursor()

            # Table for tracking uploads across platforms
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS uploaded_videos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    video_path TEXT NOT NULL,
                    platform_video_id TEXT,
                    platform_url TEXT,
                    upload_status TEXT NOT NULL,
                    uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    error_message TEXT,
                    metadata_json TEXT,
                    UNIQUE(run_id, platform)
                )
            ''')

            # Create indexes for faster lookups
            cursor.execute('''
                CREATE INDEX IF NOT EXISTS idx_uploaded_run
                ON uploaded_videos(run_id)
            ''')
            cursor.execute('''
                CREATE INDEX IF NOT EXISTS idx_uploaded_platform
                ON uploaded_videos(platform, upload_status)
            ''')
            cursor.execute('''
                CREATE INDEX IF NOT EXISTS idx_uploaded_date
                ON uploaded_videos(uploaded_at DESC)
            ''')

            conn.commit()
            logger.debug("Upload registry tables initialized with WAL mode")

    def register_upload(
        self,
        run_id: str,
        platform: str,
        video_path: str,
        video_id: Optional[str] = None,
        url: Optional[str] = None,
        status: str = "success",
        error: Optional[str] = None,
        metadata: Optional[dict] = None,
    ):
        """
        Register a video upload (successful or failed).

        Args:
            run_id: Pipeline run identifier
            platform: Platform name (youtube, instagram, tiktok, facebook)
            video_path: Local video file path
            video_id: Platform-specific video ID (if successful)
            url: Public video URL (if successful)
            status: Upload status ("success" or "failed")
            error: Error message (if failed)
            metadata: Optional metadata dict (title, description, tags)
        """
        with self.pool.acquire() as conn:
            cursor = conn.cursor()

            cursor.execute('''
                INSERT OR REPLACE INTO uploaded_videos
                (run_id, platform, video_path, platform_video_id, platform_url,
                 upload_status, uploaded_at, error_message, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                run_id,
                platform,
                video_path,
                video_id or "",
                url or "",
                status,
                datetime.now().isoformat(),
                error or "",
                json.dumps(metadata or {}, ensure_ascii=False),
            ))

            conn.commit()

            if status == "success":
                logger.info(f"Registered {platform} upload: {url}")
            else:
                logger.warning(f"Registered {platform} upload failure: {error}")

    def get_latest_successful_upload(self, platform: str, video_path: str) -> Optional[dict]:
        """
        Return latest successful upload record for platform+video_path if present.
        """
        with self.pool.acquire() as conn:
            cursor = conn.cursor()
            cursor.execute(
                '''
                SELECT run_id, platform_video_id, platform_url, uploaded_at
                FROM uploaded_videos
                WHERE platform = ?
                  AND video_path = ?
                  AND upload_status = 'success'
                ORDER BY uploaded_at DESC
                LIMIT 1
                ''',
                (platform, video_path),
            )
            row = cursor.fetchone()

        if not row:
            return None

        return {
            "run_id": row[0],
            "video_id": row[1] or "",
            "url": row[2] or "",
            "uploaded_at": row[3],
        }

    def get_upload_urls(self, run_id: str) -> Dict[str, str]:
        """
        Get all successful upload URLs for a specific run.

        Args:
            run_id: Pipeline run identifier

        Returns:
            Dict mapping platform names to URLs:
            {
                "youtube": "https://youtu.be/abc123",
                "instagram": "https://instagram.com/reel/xyz",
                ...
            }
        """
        with self.pool.acquire() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT platform, platform_url
                FROM uploaded_videos
                WHERE run_id = ?
                  AND upload_status = 'success'
                  AND platform_url IS NOT NULL
                  AND platform_url != ''
                ORDER BY uploaded_at ASC
            ''', (run_id,))

            rows = cursor.fetchall()

        return {row[0]: row[1] for row in rows}

    def get_upload_status(self, run_id: str) -> Dict[str, dict]:
        """
        Get detailed upload status for all platforms in a run.

        Args:
            run_id: Pipeline run identifier

        Returns:
            Dict mapping platform names to status details:
            {
                "youtube": {
                    "status": "success",
                    "url": "https://youtu.be/abc",
                    "video_id": "abc123",
                    "uploaded_at": "2026-02-14T12:00:00"
                },
                "instagram": {
                    "status": "failed",
                    "error": "Token expired",
                    "uploaded_at": "2026-02-14T12:05:00"
                },
                ...
            }
        """
        with self.pool.acquire() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT platform, video_path, platform_video_id, platform_url, upload_status,
                       uploaded_at, error_message
                FROM uploaded_videos
                WHERE run_id = ?
                ORDER BY uploaded_at ASC
            ''', (run_id,))

            rows = cursor.fetchall()

        result = {}
        for row in rows:
            platform, video_path, video_id, url, status, uploaded_at, error = row
            result[platform] = {
                "status": status,
                "video_path": video_path or None,
                "video_id": video_id or None,
                "url": url or None,
                "uploaded_at": uploaded_at,
            }
            if error:
                result[platform]["error"] = error

        return result

    def get_failed_uploads(self, limit: int = 50) -> List[dict]:
        """
        Get recent failed uploads for retry.

        Args:
            limit: Maximum number of failed uploads to return

        Returns:
            List of failed upload records with details:
            [
                {
                    "run_id": "abc-123",
                    "platform": "instagram",
                    "video_path": "/path/to/video.mp4",
                    "error": "Token expired",
                    "uploaded_at": "2026-02-14T12:00:00",
                    "metadata": {...}
                },
                ...
            ]
        """
        with self.pool.acquire() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT run_id, platform, video_path, error_message,
                       uploaded_at, metadata_json
                FROM uploaded_videos
                WHERE upload_status = 'failed'
                ORDER BY uploaded_at DESC
                LIMIT ?
            ''', (limit,))

            rows = cursor.fetchall()

        failed = []
        for row in rows:
            run_id, platform, video_path, error, uploaded_at, metadata_json = row
            failed.append({
                "run_id": run_id,
                "platform": platform,
                "video_path": video_path,
                "error": error,
                "uploaded_at": uploaded_at,
                "metadata": json.loads(metadata_json) if metadata_json else {},
            })

        return failed

    def get_platform_stats(self, days: int = 30) -> Dict[str, dict]:
        """
        Get upload statistics per platform for the last N days.

        Args:
            days: Number of days to look back

        Returns:
            Dict mapping platform names to stats:
            {
                "youtube": {
                    "total": 150,
                    "successful": 145,
                    "failed": 5,
                    "success_rate": 0.9667
                },
                ...
            }
        """
        cutoff_date = (datetime.now() - timedelta(days=days)).isoformat()

        with self.pool.acquire() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT platform, upload_status, COUNT(*) as count
                FROM uploaded_videos
                WHERE uploaded_at >= ?
                GROUP BY platform, upload_status
            ''', (cutoff_date,))

            rows = cursor.fetchall()

        stats = {}
        for row in rows:
            platform, status, count = row

            if platform not in stats:
                stats[platform] = {
                    "total": 0,
                    "successful": 0,
                    "failed": 0,
                    "success_rate": 0.0,
                }

            stats[platform]["total"] += count
            if status == "success":
                stats[platform]["successful"] = count
            elif status == "failed":
                stats[platform]["failed"] = count

        # Calculate success rates
        for platform, data in stats.items():
            if data["total"] > 0:
                data["success_rate"] = data["successful"] / data["total"]

        return stats

    def cleanup_old_uploads(self, days: int = 90):
        """
        Remove upload records older than N days.

        Args:
            days: Keep records newer than this many days
        """
        cutoff_date = (datetime.now() - timedelta(days=days)).isoformat()

        with self.pool.acquire() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                DELETE FROM uploaded_videos
                WHERE uploaded_at < ?
            ''', (cutoff_date,))

            deleted_count = cursor.rowcount
            conn.commit()

        logger.info(f"Cleaned up {deleted_count} upload records older than {days} days")
        return deleted_count

    def get_recent_uploads(self, limit: int = 10) -> List[dict]:
        """
        Get most recent uploads across all platforms.

        Args:
            limit: Maximum number of uploads to return

        Returns:
            List of recent upload records
        """
        with self.pool.acquire() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT run_id, platform, platform_url, upload_status, uploaded_at
                FROM uploaded_videos
                ORDER BY uploaded_at DESC
                LIMIT ?
            ''', (limit,))

            rows = cursor.fetchall()

        uploads = []
        for row in rows:
            run_id, platform, url, status, uploaded_at = row
            uploads.append({
                "run_id": run_id,
                "platform": platform,
                "url": url or None,
                "status": status,
                "uploaded_at": uploaded_at,
            })

        return uploads
