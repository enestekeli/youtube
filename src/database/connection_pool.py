"""
Thread-safe SQLite Connection Pool with WAL mode support.
Solves SQLite concurrency bottleneck for high-throughput automation.
"""

import sqlite3
import threading
from pathlib import Path
from contextlib import contextmanager
from queue import Queue, Empty
from loguru import logger
from config.settings import settings


class SQLiteConnectionPool:
    """
    Thread-safe SQLite connection pool with Write-Ahead Logging (WAL) mode.

    Features:
    - Connection pooling for reduced overhead
    - WAL mode for concurrent reads/writes
    - Automatic connection recycling
    - Thread-safe acquire/release
    """

    def __init__(
        self,
        db_path: Path,
        pool_size: int = None,
        timeout: float = None,
        enable_wal: bool = None
    ):
        if pool_size is None:
            pool_size = int(settings.sqlite_pool_size_default)
        if timeout is None:
            timeout = float(settings.sqlite_pool_timeout_sec)
        if enable_wal is None:
            enable_wal = bool(settings.sqlite_pool_enable_wal)
        self.db_path = db_path
        self.pool_size = pool_size
        self.timeout = timeout
        self.enable_wal = enable_wal

        self._pool: Queue = Queue(maxsize=pool_size)
        self._lock = threading.Lock()
        self._initialized = False

        # Pre-create connections
        self._init_pool()

    def _init_pool(self) -> None:
        """Initialize connection pool with configured connections."""
        with self._lock:
            if self._initialized:
                return

            logger.info(f"Initializing SQLite connection pool (size={self.pool_size}, WAL={'ON' if self.enable_wal else 'OFF'})")

            for _ in range(self.pool_size):
                conn = self._create_connection()
                self._pool.put(conn)

            self._initialized = True
            logger.success(f"Connection pool initialized: {self.db_path}")

    def _create_connection(self) -> sqlite3.Connection:
        """Create a new SQLite connection with optimized settings."""
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=self.timeout,
            check_same_thread=False,  # Allow sharing across threads
            # Keep explicit transaction mode so caller-side commit/rollback semantics stay consistent.
            isolation_level="DEFERRED"
        )

        # Enable WAL mode for concurrent access
        if self.enable_wal:
            conn.execute("PRAGMA journal_mode=WAL")

        # Performance optimizations
        conn.execute("PRAGMA synchronous=NORMAL")  # Faster writes (safe with WAL)
        conn.execute(f"PRAGMA cache_size={int(settings.sqlite_cache_size_kb)}")
        conn.execute("PRAGMA temp_store=MEMORY")    # In-memory temp tables
        conn.execute(f"PRAGMA mmap_size={int(settings.sqlite_mmap_size_bytes)}")

        # Enable foreign keys
        conn.execute("PRAGMA foreign_keys=ON")

        return conn

    @contextmanager
    def acquire(self):
        """
        Context manager to acquire a connection from the pool.

        Usage:
            with pool.acquire() as conn:
                conn.execute("SELECT ...")
        """
        conn = None
        try:
            # Try to get connection from pool
            try:
                conn = self._pool.get(timeout=self.timeout)
            except Empty:
                logger.warning("Connection pool exhausted, creating temporary connection")
                conn = self._create_connection()

            yield conn

        except Exception as e:
            logger.error(f"Database error: {e}")
            if conn:
                # Best-effort rollback in case caller left an open transaction.
                try:
                    conn.rollback()
                except Exception:
                    pass

                # Never return a failing connection to the pool.
                try:
                    conn.close()
                except Exception:
                    pass

                # Replenish pool with a clean connection, if possible.
                try:
                    replacement = self._create_connection()
                    try:
                        self._pool.put_nowait(replacement)
                    except Exception:
                        replacement.close()
                except Exception as replenish_error:
                    logger.warning(f"Failed to replenish connection pool after error: {replenish_error}")
                conn = None
            raise
        finally:
            # Return connection to pool
            if conn:
                try:
                    self._pool.put_nowait(conn)
                except Exception:
                    # Pool is full, close this connection
                    try:
                        conn.close()
                    except Exception:
                        pass

    def close(self) -> None:
        """Close all connections in the pool."""
        logger.info("Closing connection pool...")

        closed = 0
        while not self._pool.empty():
            try:
                conn = self._pool.get_nowait()
                conn.close()
                closed += 1
            except Exception as e:
                logger.warning(f"Error closing connection: {e}")

        logger.success(f"Closed {closed} connections")

    def checkpoint(self) -> None:
        """
        Manual WAL checkpoint (flush WAL to main database).
        Useful for ensuring data durability before shutdown.
        """
        if not self.enable_wal:
            return

        with self.acquire() as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            logger.debug("WAL checkpoint completed")


# Global pool instance (singleton pattern)
_pool_instances: dict[str, SQLiteConnectionPool] = {}
_pool_lock = threading.Lock()


def get_pool(db_path: Path, pool_size: int = None) -> SQLiteConnectionPool:
    """
    Get or create a connection pool for the given database.
    Singleton pattern ensures one pool per database file.
    """
    db_key = str(db_path.resolve())

    with _pool_lock:
        if db_key not in _pool_instances:
            _pool_instances[db_key] = SQLiteConnectionPool(
                db_path=db_path,
                pool_size=pool_size,
                enable_wal=bool(settings.sqlite_pool_enable_wal)
            )
        return _pool_instances[db_key]


def close_all_pools() -> None:
    """Close all active connection pools (call on shutdown)."""
    with _pool_lock:
        for pool in _pool_instances.values():
            pool.close()
        _pool_instances.clear()
