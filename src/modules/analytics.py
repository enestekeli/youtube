"""
Analytics tracking for video creation
"""

import json
import sqlite3
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from datetime import datetime

from loguru import logger

from config.settings import settings


class AnalyticsTracker:
    """Track video creation metrics and performance"""
    
    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = db_path or Path("analytics.db")
        self._init_db()
    
    def _init_db(self):
        """Initialize SQLite database"""
        conn = sqlite3.connect(self.db_path)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                movie_id INTEGER,
                movie_title TEXT,
                genre TEXT,
                trivia_length REAL,
                ocr_clean_start REAL,
                processing_time REAL,
                file_size_mb REAL,
                video_path TEXT,
                tts_provider TEXT,
                metadata_title TEXT,
                final_ocr_verified INTEGER,
                hook_variant TEXT,
                thumbnail_variant TEXT,
                youtube_video_id TEXT,
                run_id TEXT,
                total_cost_usd REAL,
                cost_breakdown_json TEXT
            )
        """)
        # Lightweight migration for new columns
        columns = {row[1] for row in conn.execute("PRAGMA table_info(videos)").fetchall()}
        for col, col_type in [("final_ocr_verified", "INTEGER"), 
                              ("hook_variant", "TEXT"),
                              ("thumbnail_variant", "TEXT"),
                              ("title_variant", "TEXT"),
                              ("tts_voice", "TEXT"),
                              ("description_variant", "TEXT"),
                              ("youtube_video_id", "TEXT"),
                              ("run_id", "TEXT"),
                              ("total_cost_usd", "REAL"),
                              ("cost_breakdown_json", "TEXT")]:
            if col not in columns:
                conn.execute(f"ALTER TABLE videos ADD COLUMN {col} {col_type}")
        conn.commit()
        conn.close()
        logger.debug(f"Analytics database initialized: {self.db_path}")
    
    def log_video(self, metadata: Dict):
        """
        Log video creation metrics
        """
        def _safe_str(val):
            if val is None:
                return ""
            if isinstance(val, (dict, list)):
                return str(val)
            return str(val)

        def _safe_float(val):
            try:
                if val is None:
                    return 0.0
                return float(val)
            except (ValueError, TypeError):
                return 0.0

        def _safe_int(val):
            try:
                if val is None:
                    return 0
                return int(val)
            except (ValueError, TypeError):
                return 0

        logger.debug(f"Logging video metadata to SQL: {metadata}")
        
        try:
            conn = sqlite3.connect(self.db_path)
            conn.execute("""
                INSERT INTO videos (
                    timestamp, movie_id, movie_title, genre,
                    trivia_length, ocr_clean_start, processing_time,
                    file_size_mb, video_path, tts_provider, metadata_title,
                    final_ocr_verified, hook_variant, thumbnail_variant, title_variant, tts_voice, description_variant, youtube_video_id,
                    run_id, total_cost_usd, cost_breakdown_json
                ) VALUES (
                    :ts, :mid, :mtitle, :genre, :tlen, :ocrs, :ptime, :fsize,
                    :vpath, :ttsp, :mtitle_meta, :ocrv, :hookv, :thumbv, :titlev, :ttsv, :descv, :yid,
                    :rid, :tcost, :cbreak
                )
            """, {
                "ts": datetime.now().isoformat(),
                "mid": _safe_int(metadata.get('movie_id')),
                "mtitle": _safe_str(metadata.get('movie_title')),
                "genre": _safe_str(metadata.get('genre')),
                "tlen": _safe_float(metadata.get('trivia_length')),
                "ocrs": _safe_float(metadata.get('ocr_clean_start')),
                "ptime": _safe_float(metadata.get('processing_time')),
                "fsize": _safe_float(metadata.get('file_size_mb')),
                "vpath": _safe_str(metadata.get('video_path')),
                "ttsp": _safe_str(metadata.get('tts_provider', 'unknown')),
                "mtitle_meta": _safe_str(metadata.get('metadata_title')),
                "ocrv": 1 if metadata.get('final_ocr_verified') else 0,
                "hookv": _safe_str(metadata.get('hook_variant')),
                "thumbv": _safe_str(metadata.get('thumbnail_variant')),
                "titlev": _safe_str(metadata.get('title_variant')),
                "ttsv": _safe_str(metadata.get('tts_voice')),
                "descv": _safe_str(metadata.get('description_variant')),
                "yid": _safe_str(metadata.get('youtube_video_id')),
                "rid": _safe_str(metadata.get('run_id')),
                "tcost": _safe_float(metadata.get('total_cost_usd')),
                "cbreak": _safe_str(metadata.get('cost_breakdown_json')),
            })
            conn.commit()
            conn.close()
            logger.info(f"Analytics logged for: {metadata.get('movie_title')}")
        except Exception as e:
            logger.error(f"Failed to log analytics: {e}")
            # Don't raise, we don't want analytics to break the whole pipeline
    
    def get_stats(self) -> Dict:
        """Get analytics dashboard statistics"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        stats = {}

        # --- Core metrics ---
        stats['total_videos'] = cursor.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
        avg_time = cursor.execute("SELECT AVG(processing_time) FROM videos").fetchone()[0]
        stats['avg_processing_time'] = round(avg_time, 2) if avg_time else 0
        total_size = cursor.execute("SELECT SUM(file_size_mb) FROM videos").fetchone()[0]
        stats['total_size_mb'] = round(total_size, 2) if total_size else 0
        avg_cost = cursor.execute("SELECT AVG(total_cost_usd) FROM videos").fetchone()[0]
        stats['avg_total_cost_usd'] = round(avg_cost, 6) if avg_cost else 0.0
        total_cost = cursor.execute("SELECT SUM(total_cost_usd) FROM videos").fetchone()[0]
        stats['total_cost_usd'] = round(total_cost, 4) if total_cost else 0.0

        # --- Quality ---
        ocr_rate = cursor.execute(
            "SELECT ROUND(100.0 * SUM(final_ocr_verified) / COUNT(*), 1) "
            "FROM videos WHERE final_ocr_verified IS NOT NULL"
        ).fetchone()[0]
        stats['ocr_verified_rate'] = ocr_rate if ocr_rate is not None else 0.0
        stats['youtube_uploaded'] = cursor.execute(
            "SELECT COUNT(*) FROM videos WHERE youtube_video_id IS NOT NULL AND youtube_video_id != ''"
        ).fetchone()[0]

        # --- A/B: Hook variant ---
        stats['hook_variant_counts'] = cursor.execute("""
            SELECT hook_variant, COUNT(*) as cnt,
                   ROUND(AVG(processing_time), 1) as avg_proc_sec
            FROM videos
            WHERE hook_variant IS NOT NULL AND hook_variant != ''
            GROUP BY hook_variant ORDER BY cnt DESC
        """).fetchall()

        # --- A/B: Title variant ---
        stats['title_variant_counts'] = cursor.execute("""
            SELECT title_variant, COUNT(*) as cnt
            FROM videos
            WHERE title_variant IS NOT NULL AND title_variant != ''
            GROUP BY title_variant ORDER BY cnt DESC
        """).fetchall()

        # --- A/B: Thumbnail variant ---
        stats['thumbnail_variant_counts'] = cursor.execute("""
            SELECT thumbnail_variant, COUNT(*) as cnt
            FROM videos
            WHERE thumbnail_variant IS NOT NULL AND thumbnail_variant != ''
            GROUP BY thumbnail_variant ORDER BY cnt DESC
        """).fetchall()

        # --- TTS provider distribution ---
        stats['tts_usage'] = cursor.execute("""
            SELECT tts_provider, COUNT(*) as count FROM videos
            WHERE tts_provider IS NOT NULL AND tts_provider != ''
            GROUP BY tts_provider ORDER BY count DESC
        """).fetchall()

        # --- Top genres ---
        stats['top_genres'] = cursor.execute("""
            SELECT genre, COUNT(*) as count FROM videos
            WHERE genre IS NOT NULL AND genre != ''
            GROUP BY genre ORDER BY count DESC LIMIT ?
        """, (int(settings.analytics_top_genres_limit),)).fetchall()

        # --- Recent videos ---
        stats['recent_videos'] = cursor.execute("""
            SELECT movie_title, timestamp, processing_time, hook_variant, thumbnail_variant
            FROM videos ORDER BY timestamp DESC LIMIT ?
        """, (int(settings.analytics_recent_videos_limit),)).fetchall()

        conn.close()
        return stats

    @staticmethod
    def _load_experiment_weights() -> Dict[str, Dict[str, float]]:
        """Load current A/B experiment weights from persisted JSON."""
        weights_path = settings.data_dir / "experiments.json"
        if not weights_path.exists():
            return {}
        try:
            return json.loads(weights_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    @staticmethod
    def _bar(value: float, total: int, width: int = 20) -> str:
        """Render a simple ASCII progress bar."""
        if total == 0:
            return " " * width
        filled = int(round(width * value / total))
        return "█" * filled + "░" * (width - filled)

    def print_dashboard(self):
        """Print analytics dashboard to console"""
        stats = self.get_stats()
        W = 64

        def section(title: str):
            print(f"\n{'─' * W}")
            print(f"  {title}")
            print(f"{'─' * W}")

        print("\n" + "=" * W)
        print(f"{'ANALYTICS DASHBOARD':^{W}}")
        print("=" * W)

        # --- Core ---
        section("Overview")
        total = stats['total_videos']
        print(f"  Total videos produced : {total}")
        print(f"  YouTube uploaded       : {stats['youtube_uploaded']}")
        print(f"  OCR quality gate pass  : {stats['ocr_verified_rate']:.1f}%")
        print(f"  Avg processing time    : {stats['avg_processing_time']:.1f}s")
        print(f"  Total storage          : {stats['total_size_mb']:.1f} MB")
        print(f"  Total API cost         : ${stats['total_cost_usd']:.4f}")
        print(f"  Avg cost / video       : ${stats['avg_total_cost_usd']:.6f}")

        # --- A/B: Hook variant ---
        hook_rows: List[Tuple] = stats['hook_variant_counts']
        if hook_rows:
            section("A/B — Hook Variant")
            hook_total = sum(r[1] for r in hook_rows)
            for variant, cnt, avg_proc in hook_rows:
                pct = 100.0 * cnt / hook_total if hook_total else 0
                bar = self._bar(cnt, hook_total)
                print(f"  {variant:<22} {bar} {cnt:>4} ({pct:5.1f}%)  proc={avg_proc}s")

        # --- A/B: Thumbnail variant ---
        thumb_rows: List[Tuple] = stats['thumbnail_variant_counts']
        if thumb_rows:
            section("A/B — Thumbnail Variant")
            thumb_total = sum(r[1] for r in thumb_rows)
            for variant, cnt in thumb_rows:
                pct = 100.0 * cnt / thumb_total if thumb_total else 0
                bar = self._bar(cnt, thumb_total)
                print(f"  {variant:<22} {bar} {cnt:>4} ({pct:5.1f}%)")

        # --- A/B: Title variant ---
        title_rows: List[Tuple] = stats.get('title_variant_counts', [])
        if title_rows:
            section("A/B — Title Variant")
            title_total = sum(r[1] for r in title_rows)
            for variant, cnt in title_rows:
                pct = 100.0 * cnt / title_total if title_total else 0
                bar = self._bar(cnt, title_total)
                print(f"  {variant:<22} {bar} {cnt:>4} ({pct:5.1f}%)")

        # --- Experiment weights (FeedbackLoop learning) ---
        weights = self._load_experiment_weights()
        if weights:
            section("Experiment Weights (FeedbackLoop learned)")
            for exp_name, variants in weights.items():
                print(f"  [{exp_name}]")
                sorted_v = sorted(variants.items(), key=lambda x: x[1], reverse=True)
                for vname, w in sorted_v:
                    bar = self._bar(w, 1.0, width=16)
                    print(f"    {vname:<24} {bar} {w:.3f}")

        # --- TTS ---
        if stats['tts_usage']:
            section("TTS Provider Usage")
            tts_total = sum(r[1] for r in stats['tts_usage'])
            for provider, cnt in stats['tts_usage']:
                pct = 100.0 * cnt / tts_total if tts_total else 0
                bar = self._bar(cnt, tts_total)
                print(f"  {provider:<22} {bar} {cnt:>4} ({pct:5.1f}%)")

        # --- Genres ---
        if stats['top_genres']:
            section("Top Genres")
            genre_total = sum(r[1] for r in stats['top_genres'])
            for genre, cnt in stats['top_genres']:
                pct = 100.0 * cnt / genre_total if genre_total else 0
                bar = self._bar(cnt, genre_total)
                print(f"  {genre:<22} {bar} {cnt:>4} ({pct:5.1f}%)")

        # --- Recent ---
        recent: List[Tuple] = stats['recent_videos']
        if recent:
            section("Recent Videos")
            for row in recent:
                title, ts, proc_time, hookv, thumbv = row
                try:
                    dt = datetime.fromisoformat(ts).strftime("%Y-%m-%d %H:%M")
                except Exception:
                    dt = ts
                hookv = hookv or "-"
                thumbv = thumbv or "-"
                print(f"  {dt}  {(title or 'N/A')[:30]:<30}  {proc_time or 0:.0f}s")
                print(f"           hook={hookv}  thumb={thumbv}")

        print("\n" + "=" * W + "\n")
