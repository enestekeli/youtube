"""
Semantic trivia deduplication using embeddings + cosine similarity.

V2 Features:
- Cost tracking for embedding API calls
"""

from __future__ import annotations

import json
import hashlib
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import List, Optional

from loguru import logger
from openai import AsyncOpenAI

from config.settings import settings
from database.connection_pool import get_pool
from utils.cost_tracker import BudgetExceededError
from utils.rate_limiter import wait_for_rate_limit


@dataclass
class SemanticDedupeResult:
    is_duplicate: bool
    embedding: Optional[List[float]]


class SemanticDeduper:
    """
    Store and compare embeddings to detect semantically similar trivia.
    """

    def __init__(self, db_path: Optional[str] = None):
        self.enabled = bool(settings.semantic_dedupe_enabled and settings.openai_api_key)
        self.model = settings.semantic_dedupe_model
        self.threshold = settings.semantic_dedupe_threshold
        self.max_samples = settings.semantic_dedupe_max_samples
        self.client = AsyncOpenAI(api_key=settings.openai_api_key) if self.enabled else None
        self.db_path = db_path or str(settings.root_dir / "automation_registry.db")
        from pathlib import Path
        self.pool = get_pool(Path(self.db_path))
        self._init_db()

        # ğŸ†• Cost tracker (lazy import to avoid circular dependencies)
        self._cost_tracker = None

    def _init_db(self) -> None:
        if not self.enabled:
            return
        with self.pool.acquire() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS content_embeddings (
                    content_hash  TEXT PRIMARY KEY,
                    embedding     TEXT NOT NULL,
                    created_at    TEXT NOT NULL,
                    model_version TEXT
                )
            """)
            # Migration: add model_version column to pre-existing tables
            try:
                conn.execute(
                    "ALTER TABLE content_embeddings ADD COLUMN model_version TEXT"
                )
            except Exception:
                pass  # Column already exists
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_content_embeddings_created "
                "ON content_embeddings(created_at)"
            )
            conn.commit()
        # Prune stale embeddings on startup so the table does not grow unbounded.
        ttl_days = int(getattr(settings, "semantic_dedupe_ttl_days", 30))
        self.cleanup_old_embeddings(days=ttl_days)

    @property
    def cost_tracker(self):
        """Lazy load cost tracker to avoid circular imports"""
        if self._cost_tracker is None:
            from utils.cost_tracker import get_cost_tracker
            self._cost_tracker = get_cost_tracker()
        return self._cost_tracker

    @staticmethod
    def _hash_text(text: str) -> str:
        return hashlib.md5(text.lower().strip().encode()).hexdigest()

    @staticmethod
    def _cosine(a: List[float], b: List[float]) -> float:
        if not a or not b or len(a) != len(b):
            return 0.0
        dot = 0.0
        na = 0.0
        nb = 0.0
        for x, y in zip(a, b):
            dot += x * y
            na += x * x
            nb += y * y
        denom = math.sqrt(na) * math.sqrt(nb)
        return dot / denom if denom else 0.0

    def _load_recent_embeddings(self, limit: int) -> List[List[float]]:
        """Load recent embeddings, filtering to the current model version only.

        Embeddings produced by a different model have incompatible dimensions and
        must not be compared with the current model's output.
        """
        if not self.enabled:
            return []
        with self.pool.acquire() as conn:
            rows = conn.execute(
                """
                SELECT embedding FROM content_embeddings
                WHERE model_version = ? OR model_version IS NULL
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (self.model, limit),
            ).fetchall()
        embeddings: List[List[float]] = []
        for (emb_str,) in rows:
            try:
                vec = json.loads(emb_str)
                # Guard: skip vectors whose dimension does not match the current
                # model's expected output (e.g. ada-002 → 1536, text-embedding-3-large → 3072).
                if embeddings and len(vec) != len(embeddings[0]):
                    continue
                embeddings.append(vec)
            except Exception:
                continue
        return embeddings

    async def _embed(self, text: str, run_id: str = None) -> List[float]:
        """
        Generate embedding for text.

        Args:
            text: Text to embed
            run_id: Pipeline run ID (for cost tracking)

        Returns:
            Embedding vector
        """
        if not self.client:
            return []

        await wait_for_rate_limit("openai")
        response = await self.client.embeddings.create(model=self.model, input=text)
        embedding = response.data[0].embedding

        # Track embedding cost using API-reported usage.
        if run_id:
            try:
                usage = getattr(response, "usage", None)
                tokens = int(getattr(usage, "prompt_tokens", 0) or getattr(usage, "total_tokens", 0) or 0)
                if tokens > 0:
                    cost = self.cost_tracker.record_embedding_call(run_id=run_id, tokens=tokens)
                    logger.debug(f"Embedding cost: ${cost:.6f} ({tokens} tokens)")
                else:
                    logger.warning("Embedding usage tokens unavailable; skipping embedding cost record.")
            except BudgetExceededError:
                raise
            except Exception as e:
                logger.warning(f"Cost tracking failed: {e}")

        return embedding

    async def check(self, text: str, run_id: str = None) -> SemanticDedupeResult:
        """
        Returns (is_duplicate, embedding). If disabled, returns (False, None).

        Args:
            text: Text to check for duplicates
            run_id: Pipeline run ID (for cost tracking)
        """
        if not self.enabled:
            return SemanticDedupeResult(False, None)

        try:
            embedding = await self._embed(text, run_id=run_id)
        except Exception as e:
            logger.warning(f"Semantic dedupe embedding failed: {e}")
            return SemanticDedupeResult(False, None)

        samples = self._load_recent_embeddings(self.max_samples)
        for existing in samples:
            if self._cosine(embedding, existing) >= self.threshold:
                return SemanticDedupeResult(True, embedding)

        return SemanticDedupeResult(False, embedding)

    def _store_embedding(self, text: str, embedding: Optional[List[float]] = None) -> None:
        """Persist embedding alongside its model version for future comparisons."""
        if not self.enabled or not embedding:
            return
        content_hash = self._hash_text(text)
        with self.pool.acquire() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO content_embeddings "
                "(content_hash, embedding, created_at, model_version) "
                "VALUES (?, ?, ?, ?)",
                (content_hash, json.dumps(embedding), datetime.now().isoformat(), self.model),
            )
            conn.commit()
            logger.debug(f"Stored embedding for content hash: {content_hash} (model: {self.model})")

    def register(self, text: str, embedding: Optional[List[float]] = None) -> None:
        """Legacy wrapper for _store_embedding"""
        self._store_embedding(text, embedding)

    def cleanup_old_embeddings(self, days: int = 30) -> int:
        """Delete embeddings older than *days* to keep the table size bounded.

        Returns the number of rows deleted.
        """
        if not self.enabled:
            return 0
        cutoff = (datetime.now() - timedelta(days=days)).isoformat()
        try:
            with self.pool.acquire() as conn:
                cursor = conn.execute(
                    "DELETE FROM content_embeddings WHERE created_at < ?",
                    (cutoff,),
                )
                conn.commit()
                deleted = cursor.rowcount
            if deleted:
                logger.info(
                    f"SemanticDeduper: pruned {deleted} embeddings older than {days} days"
                )
            return deleted
        except Exception as e:
            logger.warning(f"SemanticDeduper: embedding cleanup failed: {e}")
            return 0

    async def close(self) -> None:
        """Release API client resources to avoid hanging process on exit."""
        if not self.client:
            return
        try:
            await self.client.close()
        except Exception:
            pass

