"""
Persistent registry for tracking processed videos and metadata.
Prevents duplicate content and helps avoid shadow bans.

V2 Features:
- Thread-safe connection pooling
- WAL mode for concurrent access
- Zero lock contention
"""

import hashlib
import re
from typing import Optional
from pathlib import Path
from loguru import logger
from config.settings import settings
from database.connection_pool import get_pool

class VideoRegistry:
    """ SQLite-based registry for content deduplication with connection pooling. """

    def __init__(self, db_path: Optional[Path] = None):
        if db_path is None:
            db_path = settings.root_dir / "automation_registry.db"

        self.db_path = db_path
        self.pool = get_pool(db_path, pool_size=int(settings.sqlite_pool_size_default))
        self._init_db()

    def _init_db(self):
        """ Initialize registry tables with optimized schema. """
        with self.pool.acquire() as conn:
            cursor = conn.cursor()

            # Table for processed video IDs
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS processed_clips (
                    video_id TEXT PRIMARY KEY,
                    title TEXT,
                    processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            # Migration check: Add title column if missing
            try:
                cursor.execute('ALTER TABLE processed_clips ADD COLUMN title TEXT')
            except Exception:
                pass  # Column likely exists

            # Table for movie trivia deduplication
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS processed_content (
                    content_hash TEXT PRIMARY KEY,
                    tmdb_id INTEGER,
                    processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')

            # Table for perceptual hashes of processed videos
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS processed_phash (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    phash TEXT NOT NULL,
                    video_id TEXT,
                    processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')

            # Create indexes for faster lookups
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_clips_date ON processed_clips(processed_at)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_content_tmdb ON processed_content(tmdb_id)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_phash_date ON processed_phash(processed_at)')

            conn.commit()
            logger.debug("Registry tables initialized with WAL mode")

    @staticmethod
    def _normalize_video_id(value: str) -> str:
        """
        Normalize a YouTube video ID from a raw ID or URL.
        Falls back to the original value if no 11-char ID is found.
        """
        if not value:
            return ""
        value = value.strip()
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", value):
            return value
        match = re.search(r"([A-Za-z0-9_-]{11})", value)
        return match.group(1) if match else value

    def is_clip_processed(self, video_id: str) -> bool:
        """ Check if a YouTube video has already been used. """
        normalized = self._normalize_video_id(video_id)
        with self.pool.acquire() as conn:
            cursor = conn.cursor()
            cursor.execute(
                'SELECT 1 FROM processed_clips WHERE video_id = ?',
                (normalized,),
            )
            return cursor.fetchone() is not None

    def get_recent_titles(self, limit: int = 20) -> list[str]:
        """Get titles of recently processed videos for deduplication."""
        with self.pool.acquire() as conn:
            cursor = conn.execute(
                "SELECT title FROM processed_clips WHERE title IS NOT NULL AND title != '' ORDER BY processed_at DESC LIMIT ?",
                (limit,)
            )
            return [row[0] for row in cursor.fetchall()]

    def is_title_processed(self, title: str) -> bool:
        """Check if a specific movie title has already been processed (case-insensitive)."""
        if not title:
            return False
        
        normalized_title = title.lower().strip()
        with self.pool.acquire() as conn:
            cursor = conn.cursor()
            # Check simple equality
            cursor.execute('SELECT 1 FROM processed_clips WHERE lower(title) = ?', (normalized_title,))
            if cursor.fetchone():
                return True
            
            # Check for close matches (e.g. "The Matrix" vs "Matrix") in recent history
            # This is a bit expensive for full table scan, so we limit to recent entries if needed
            # For now, simple exact match on normalized title is safer/faster
            return False

    def is_title_processed_recently(self, title: str, limit: int = 20) -> bool:
        """
        Check if a movie title appears in the most recently processed clips.
        Uses substring/keyword matching against the last `limit` titles.
        """
        if not title:
            return False
        
        clean_title = title.lower().strip()
        recent = self.get_recent_titles(limit=limit)
        for recent_title in recent:
            r = recent_title.lower().strip()
            # Substring match: "Inception" found in "Inception - Dream Scene"
            if clean_title in r or r in clean_title:
                return True
        return False


    def is_content_similar(self, text: str) -> bool:
        """ Check if similar trivia content has been generated. """
        content_hash = hashlib.md5(text.lower().strip().encode()).hexdigest()
        with self.pool.acquire() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT 1 FROM processed_content WHERE content_hash = ?', (content_hash,))
            return cursor.fetchone() is not None

    def register_video(self, video_id: str, tmdb_id: Optional[int] = None, text: Optional[str] = None, title: Optional[str] = None):
        """ Record a successful video generation. """
        normalized = self._normalize_video_id(video_id)
        with self.pool.acquire() as conn:
            cursor = conn.cursor()

            # Register clip
            if normalized:
                cursor.execute(
                    'INSERT OR IGNORE INTO processed_clips (video_id, title) VALUES (?, ?)',
                    (normalized, title or "")
                )
                # Update title if it was missing (for re-registrations)
                cursor.execute(
                    'UPDATE processed_clips SET title = ? WHERE video_id = ? AND (title IS NULL OR title = "")',
                    (title or "", normalized)
                )

            # Register content hash
            if text:
                content_hash = hashlib.md5(text.lower().strip().encode()).hexdigest()
                cursor.execute('INSERT OR IGNORE INTO processed_content (content_hash, tmdb_id) VALUES (?, ?)',
                               (content_hash, tmdb_id))

            conn.commit()
            if normalized:
                logger.info(f"Registry: Registered video {normalized} (TMDB: {tmdb_id})")
            else:
                logger.warning("Registry: Skipped registration (empty video ID)")

    def is_phash_similar(self, phash: str, max_distance: int = None) -> bool:
        """Check if a perceptual hash is visually similar to any existing entry."""
        if not phash:
            return False
        if max_distance is None:
            max_distance = int(settings.phash_max_distance)

        # OPTIMIZATION: Only check last N videos instead of full table scan
        # This prevents O(n) complexity scaling with database size
        limit = int(settings.phash_similarity_check_limit)

        with self.pool.acquire() as conn:
            # Query with LIMIT and ORDER BY for recent videos
            cursor = conn.execute(
                "SELECT phash FROM processed_phash ORDER BY processed_at DESC LIMIT ?",
                (limit,)
            )

            from utils.perceptual_hash import hamming_distance

            # Early exit on first match (batched iteration)
            for (existing,) in cursor:
                if hamming_distance(phash, existing) <= max_distance:
                    return True

        return False

    def register_phash(self, phash: str, video_id: Optional[str] = None) -> None:
        """Record a perceptual hash for visual deduplication."""
        if not phash:
            return
        with self.pool.acquire() as conn:
            conn.execute(
                "INSERT INTO processed_phash (phash, video_id) VALUES (?, ?)",
                (phash, video_id),
            )
            conn.commit()

    def checkpoint(self) -> None:
        """Force WAL checkpoint (useful before shutdown)."""
        self.pool.checkpoint()

    def close(self) -> None:
        """Close connection pool."""
        self.pool.close()
