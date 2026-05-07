"""
Quick feedback-loop status check.

Shows:
- Hook/thumbnail variant counts from analytics.db
- Count of rows with youtube_video_id
- Whether data/experiments.json exists and current weights (if present)
- Basic readiness for feedback optimization

Usage:
    python scripts/check_feedback_status.py
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
for p in (ROOT, SRC):
    p_str = str(p)
    if p_str not in sys.path:
        sys.path.insert(0, p_str)

try:
    from config.settings import settings  # type: ignore
except Exception:
    settings = None


def query_all(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[tuple]:
    return conn.execute(sql, params).fetchall()


def main() -> int:
    analytics_db = ROOT / "analytics.db"
    data_dir = (settings.data_dir if settings else ROOT / "data")
    experiments_file = data_dir / "experiments.json"
    feedback_min_samples = int(getattr(settings, "feedback_min_samples", 3))

    print("=== FEEDBACK STATUS ===")
    print(f"Project root        : {ROOT}")
    print(f"Analytics DB        : {analytics_db}")
    print(f"Experiments file    : {experiments_file}")
    print(f"feedback_min_samples: {feedback_min_samples}")
    print()

    if not analytics_db.exists():
        print("analytics.db bulunamadi.")
        return 1

    conn = sqlite3.connect(analytics_db)
    try:
        hook_rows = query_all(
            conn,
            """
            SELECT hook_variant, COUNT(*)
            FROM videos
            WHERE COALESCE(hook_variant, '') <> ''
            GROUP BY hook_variant
            ORDER BY COUNT(*) DESC
            """,
        )
        thumb_rows = query_all(
            conn,
            """
            SELECT thumbnail_variant, COUNT(*)
            FROM videos
            WHERE COALESCE(thumbnail_variant, '') <> ''
            GROUP BY thumbnail_variant
            ORDER BY COUNT(*) DESC
            """,
        )
        youtube_id_count = conn.execute(
            """
            SELECT COUNT(*) FROM videos
            WHERE COALESCE(youtube_video_id, '') <> ''
            """
        ).fetchone()[0]
    finally:
        conn.close()

    print("Variant counts")
    print(f"HOOK  : {hook_rows}")
    print(f"THUMB : {thumb_rows}")
    print(f"YouTube IDs (non-empty): {youtube_id_count}")
    print()

    print("Min-sample readiness")
    if hook_rows:
        ready_hooks = [name for name, count in hook_rows if int(count) >= feedback_min_samples]
        print(f"Hook variants >= min sample ({feedback_min_samples}): {ready_hooks or 'none'}")
    else:
        print("Hook variants >= min sample: none")

    if thumb_rows:
        ready_thumbs = [name for name, count in thumb_rows if int(count) >= feedback_min_samples]
        print(f"Thumb variants >= min sample ({feedback_min_samples}): {ready_thumbs or 'none'}")
    else:
        print("Thumb variants >= min sample: none")
    print()

    print("Experiments weights")
    if experiments_file.exists():
        try:
            data = json.loads(experiments_file.read_text(encoding="utf-8"))
            print("experiments.json mevcut")
            print(json.dumps(data, indent=2, ensure_ascii=False))
        except Exception as e:
            print(f"experiments.json okunamadi: {e}")
    else:
        print("experiments.json yok (henüz weight update/save olmamış olabilir)")

    print()
    print("Interpretation")
    if youtube_id_count == 0:
        print("- YouTube upload ID yoksa feedback YouTube metriklerini kullanamaz.")
    if not experiments_file.exists():
        print("- Dosya yoksa sistem hala default weights kullanuyor olabilir.")
        print("- Bu, feedback bozuk demek degil; update kosulu tetiklenmemis olabilir.")
    else:
        print("- experiments.json varsa en az bir weight update/save olmus demektir.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
