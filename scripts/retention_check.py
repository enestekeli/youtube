import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from config.settings import settings
from modules.analytics_client import YouTubeAnalyticsClient
import sqlite3
from pathlib import Path

print("=" * 60)
print("YOUTUBE RETENTION ANALIZI")
print("=" * 60)

# 1. Son 10 YouTube videosunu bul
db = Path("analytics.db")
if not db.exists():
    print("analytics.db yok!")
    exit()

conn = sqlite3.connect(str(db))
conn.row_factory = sqlite3.Row
rows = conn.execute("""
    SELECT youtube_video_id, movie_title, hook_variant, title_variant, processing_time
    FROM videos 
    WHERE youtube_video_id IS NOT NULL AND youtube_video_id != ''
    ORDER BY timestamp DESC LIMIT 10
""").fetchall()
conn.close()

if not rows:
    print("YouTube yuklemesi olan video yok!")
    exit()

print(f"\nSon {len(rows)} YouTube videosu:\n")
for r in rows:
    print(f"  {r['youtube_video_id']} | {r['movie_title'][:25] or '?':25} | hook={r['hook_variant'] or '-':18} | title_var={r['title_variant'] or '-':15} | proc={r['processing_time']:.0f}s")

# 2. YouTube Analytics API'ye baglan
print("\n" + "-" * 60)
print("YouTube Analytics API baglaniyor...")
client = YouTubeAnalyticsClient()

if not client.authenticate():
    print("YouTube Analytics API baglanamadi! token.json / client_secret.json kontrol et.")
    exit()

print("Baglandi!")

# 3. Her video icin metrik cek
print("\n" + "=" * 60)
print("VIDEO BAZINDA PERFORMANS")
print("=" * 60)

for idx, r in enumerate(rows[:5], 1):
    vid = r['youtube_video_id']
    print(f"\n{idx}. {vid} ({r['movie_title']})")
    print(f"   Hook: {r['hook_variant']} | Title: {r['title_variant']}")

    # Basic metrics
    metrics = client.get_video_metrics(vid)
    if metrics:
        views = metrics.get('views', 0)
        retention = metrics.get('avg_view_percentage', 0) * 100
        likes = metrics.get('likes', 0)
        comments = metrics.get('comments', 0)
        shares = metrics.get('shares', 0)
        print(f"   Views: {views} | Retention: {retention:.1f}% | Likes: {likes} | Comments: {comments} | Shares: {shares}")

    # Audience retention (drop-off)
    retention_data = client.get_audience_retention(vid)
    if retention_data:
        print(f"   Drop-off noktalari ({len(retention_data)} data point):")
        for point in retention_data[:15]:
            ratio = point.get('time_ratio', 0)
            rr = point.get('relative_retention', 0)
            bar = "#" * int(rr / 10) + "-" * (10 - int(rr / 10))
            pct_time = int(ratio * 100)
            print(f"     %{pct_time:3d} | {bar} | {rr:.1f}")
    elif client.analytics_api_disabled:
        print("   (Audience retention API kapali)")
    else:
        print("   (Retention verisi yok)")

print("\n" + "=" * 60)
print("ONERILER:")
print("=" * 60)
print("""
  1. %0-10 arasi retention yuksekse (>90) → HOK iyi, devam
  2. %10-30 arasi dusus varsa → MID-VIDEO re-hook zayif
  3. %30+ keskin dusus → LOOP ENDING calismiyor
  4. %0-3 retention dusukse → ILK KELIME zayif
""")
