import sqlite3, json
from pathlib import Path

db = Path("analytics.db")
exp = Path("data/experiments.json")

print("=" * 60)
print("A/B TEST PERFORMANS RAPORU")
print("=" * 60)

if db.exists():
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row

    # --- Hook variant ---
    print("\n  HOOK VARYANTLARI (viral_hook_style)")
    print("  " + "-" * 50)
    rows = conn.execute("""
        SELECT hook_variant, COUNT(*) as cnt
        FROM videos WHERE hook_variant IS NOT NULL AND hook_variant != ''
        GROUP BY hook_variant ORDER BY cnt DESC
    """).fetchall()
    total = sum(r["cnt"] for r in rows) if rows else 1
    for r in rows:
        pct = 100.0 * r["cnt"] / total
        bar = "#" * int(pct / 5) + "-" * (20 - int(pct / 5))
        print(f"  {r['hook_variant']:<22} {bar} {r['cnt']:>4} (%{pct:5.1f})")

    # --- Title variant ---
    print("\n  TITLE VARYANTLARI (title_style)")
    print("  " + "-" * 50)
    rows = conn.execute("""
        SELECT title_variant, COUNT(*) as cnt
        FROM videos WHERE title_variant IS NOT NULL AND title_variant != ''
        GROUP BY title_variant ORDER BY cnt DESC
    """).fetchall()
    total = sum(r["cnt"] for r in rows) if rows else 1
    for r in rows:
        pct = 100.0 * r["cnt"] / total
        bar = "#" * int(pct / 5) + "-" * (20 - int(pct / 5))
        print(f"  {r['title_variant']:<22} {bar} {r['cnt']:>4} (%{pct:5.1f})")

    # --- Thumbnail variant ---
    print("\n  THUMBNAIL VARYANTLARI (thumbnail_style)")
    print("  " + "-" * 50)
    rows = conn.execute("""
        SELECT thumbnail_variant, COUNT(*) as cnt
        FROM videos WHERE thumbnail_variant IS NOT NULL AND thumbnail_variant != ''
        GROUP BY thumbnail_variant ORDER BY cnt DESC
    """).fetchall()
    total = sum(r["cnt"] for r in rows) if rows else 1
    for r in rows:
        pct = 100.0 * r["cnt"] / total
        bar = "#" * int(pct / 5) + "-" * (20 - int(pct / 5))
        print(f"  {r['thumbnail_variant']:<22} {bar} {r['cnt']:>4} (%{pct:5.1f})")

    # --- YouTube uploads with metrics ---
    print("\n  YOUTUBE PERFORMANS (son 20 video)")
    print("  " + "-" * 50)
    rows = conn.execute("""
        SELECT movie_title, hook_variant, title_variant, thumbnail_variant,
               youtube_video_id, processing_time, timestamp
        FROM videos WHERE youtube_video_id IS NOT NULL AND youtube_video_id != ''
        ORDER BY timestamp DESC LIMIT 20
    """).fetchall()
    if rows:
        for r in rows:
            mid = (r["movie_title"] or "?")[:25]
            print(f"  {mid:<25} hook={r['hook_variant'] or '-':<18} title={r['title_variant'] or '-':<18} thumb={r['thumbnail_variant'] or '-':<10} yt={r['youtube_video_id']}")
    else:
        print("  (YouTube yuklemesi yapilmis video yok)")

    # --- Total counts ---
    total_videos = conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
    total_yt = conn.execute("SELECT COUNT(*) FROM videos WHERE youtube_video_id IS NOT NULL AND youtube_video_id != ''").fetchone()[0]
    print(f"\n  Toplam uretilen video: {total_videos}")
    print(f"  YouTube yuklenen:      {total_yt}")

    conn.close()
else:
    print("analytics.db bulunamadi")

# --- Experiment weights ---
if exp.exists():
    print("\n  FEEDBACK LOOP OGRENILMIS AGIRLIKLAR")
    print("  " + "-" * 50)
    data = json.loads(exp.read_text(encoding="utf-8"))
    for exp_name, variants in data.items():
        print(f"  [{exp_name}]")
        sorted_v = sorted(variants.items(), key=lambda x: x[1], reverse=True)
        for vname, w in sorted_v:
            bar = "#" * int(w * 20) + "-" * (20 - int(w * 20))
            emoji = "WIN" if w == sorted_v[0][1] else "   "
            print(f"    {emoji} {vname:<24} {bar} {w:.3f}")
else:
    print("experiments.json bulunamadi")

print("\n" + "=" * 60)
print("NOT: YouTube Analytics API bagli degilse, feedback loop proxy skor kullanir.")
print("Gerçek retention/CTR verisi icin YouTube Analytics API aktif olmali.")
print("=" * 60)
