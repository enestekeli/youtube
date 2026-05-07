"""
Data pipeline trace — metrics nereden geliyor, nasil isleniyor.
"""
import json, sqlite3
from pathlib import Path

# -------------------------------------------------------
# 1. YouTube Yetkilendirme
# -------------------------------------------------------
print("=" * 70)
print("1. YOUTUBE YETKILENDIRME")
print("=" * 70)

token_path = Path("youtube_analytics_token.json")
if not token_path.is_file():
    token_path = Path("youtube_upload_token.json")
if not token_path.is_file():
    token_path = Path("token.json")
if token_path.is_file():
    data = json.loads(token_path.read_text())
    scopes = data.get("scopes", data.get("scope", []))
    print(f"  Dosya: token.json")
    print(f"  Client ID: {(data.get('client_id', '?') or '?')[:30]}...")
    if isinstance(scopes, str):
        scopes = scopes.split()
    for s in scopes:
        print(f"  Scope: {s}")
    has_refresh = "refresh_token" in data
    print(f"  Refresh token: {'VAR' if has_refresh else 'YOK (sadece access)'}")
else:
    print("  Token dosyasi YOK -> YouTube Analytics API CALISMAZ!")
    print(f"  Kontrol edilen: youtube_analytics_token.json, youtube_upload_token.json")

analytics_token = Path("youtube_analytics_token.json")
client_secret = Path("client_secret.json")
print(f"  analytics_token.json: {'VAR' if analytics_token.exists() else 'YOK'}")
print(f"  client_secret.json:   {'VAR' if client_secret.exists() else 'YOK'}")

# -------------------------------------------------------
# 2. Google Cloud'da hangi API'ler aktif?
# -------------------------------------------------------
print("\n" + "=" * 70)
print("2. KULLANILAN GOOGLE API'LERI")
print("=" * 70)
print("""
  [YouTube Analytics API v2]
    Endpoint: youtubeAnalytics.reports().query()
    Gereken scope: https://www.googleapis.com/auth/yt-analytics.readonly
    Verdigi veri: views, averageViewPercentage, likes, dislikes,
                   comments, shares, audienceWatchRatio
    Her video icin ayri sorgu: filters=video==VIDEO_ID

  [YouTube Data API v3]
    Endpoint: youtube.channels().list(mine=True)
              youtube.videos().list(part=snippet,statistics)
    Gereken scope: https://www.googleapis.com/auth/youtube.readonly
    Verdigi veri: Kanal ID, video basliklari, kategori

  [Google OAuth 2.0]
    Endpoint: accounts.google.com/o/oauth2/token
    client_secret.json + token.json ile access token alir
""")

# -------------------------------------------------------
# 3. Analytics DB
# -------------------------------------------------------
print("=" * 70)
print("3. ANALYTICS.DB (LOKAL SQLITE)")
print("=" * 70)

db = Path("analytics.db")
if db.exists():
    conn = sqlite3.connect(str(db))
    cols = conn.execute("PRAGMA table_info(videos)").fetchall()

    total = conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
    yt_count = conn.execute(
        "SELECT COUNT(*) FROM videos WHERE youtube_video_id IS NOT NULL AND youtube_video_id != ''"
    ).fetchone()[0]

    print(f"  Kayit sayisi: {total}")
    print(f"  YouTube ID'si olan: {yt_count}")
    print(f"  YouTube ID'si OLMAYAN: {total - yt_count}")
    print(f"\n  Kolonlar:")
    for c in cols:
        print(f"    {c[1]:30} {c[2]}")

    # Son 2 kayit
    rows = conn.execute(
        "SELECT movie_title, hook_variant, thumbnail_variant, title_variant, youtube_video_id, processing_time FROM videos ORDER BY id DESC LIMIT 2"
    ).fetchall()
    print(f"\n  Son 2 kayit:")
    for r in rows:
        print(
            f"    Film: {r[0] or '?':30} hook={r[1] or '-':20} thumb={r[2] or '-':12} title_var={r[3] or '-':20} yt={r[4] or 'YOK'}"
        )

    conn.close()
else:
    print("  analytics.db BULUNAMADI!")

# -------------------------------------------------------
# 4. Feedback akisi
# -------------------------------------------------------
print("\n" + "=" * 70)
print("4. FEEDBACK LOOP VERI AKISI (adim adim)")
print("=" * 70)
print("""
  STEP 1: _collect_variant_performance()
    SQL: SELECT hook_variant, thumbnail_variant, title_variant, youtube_video_id
         FROM videos
         WHERE hook_variant IS NOT NULL
         ORDER BY timestamp DESC LIMIT 100
    -> Son 100 videonun varyant + YouTube ID bilgisi alinir

  STEP 2: _fetch_youtube_metrics()
    Eger youtube_video_id VARSA:
      YouTube Analytics API cagrilir
      -> views, averageViewPercentage, likes, comments, shares doner
    
    Eger youtube_video_id YOKSA:
      API cagrilmaz, metrics = None

  STEP 3: _composite_score(metrics)
    Eger API verisi VARSA:
      engagement_rate = (likes + comments + shares) / views
      score = avg_view_percentage * (1 + engagement_rate * 10)
    
    Eger API verisi YOKSA:
      score = log10(views) / 6  (proxy — izlenme sayisi logaritmik)

  STEP 4: _optimize_experiment()
    Her varyantin ortalama skoru hesaplanir
    En iyi varyant +0.05, en kotu varyant -0.05 agirlik
    Floor: 0.05 (hicbir varyant sifira inmez)
    
    Ornegin:
      direct_question ort: 0.72  -> +0.05 = 0.77
      curiosity_gap  ort: 0.31  -> -0.05 = 0.26  (ama floor 0.05!)

  STEP 5: experiments.json'a kaydedilir
    Bir sonraki pipeline run'inda yeni agirliklarla varyant secilir
""")

# -------------------------------------------------------
# 5. Guncel agirliklar
# -------------------------------------------------------
print("=" * 70)
print("5. GUNCEL A/B AGIRLIKLARI (experiments.json)")
print("=" * 70)

exp_path = Path("data/experiments.json")
if exp_path.exists():
    data = json.loads(exp_path.read_text(encoding="utf-8"))
    for exp_name, variants in data.items():
        print(f"\n  [{exp_name}]")
        sorted_v = sorted(variants.items(), key=lambda x: x[1], reverse=True)
        for name, w in sorted_v:
            bar = "#" * int(w * 30) + "-" * (30 - int(w * 30))
            print(f"    {name:<24} {bar} {w:.3f}")

# -------------------------------------------------------
# 6. Ozet
# -------------------------------------------------------
print("\n" + "=" * 70)
print("6. OZET — VERI NEREDEN GELIYOR?")
print("=" * 70)
print("""
  IZLEME SAYISI (views):
    -> YouTube Analytics API > reports().query()
    -> metrics='views'
    -> NOT: Views dogrudan composite score'da kullanilmiyor,
           sadece engagement_rate hesaplamada payda olarak var.

  IZLENME YUZDESI (retention %):
    -> YouTube Analytics API > reports().query()
    -> metrics='averageViewPercentage'
    -> Composite score'un ANA bileseni.
    -> "Video % kaci izlenmis?" sorusuna cevap.

  LIKE / YORUM / PAYLASIM:
    -> YouTube Analytics API > reports().query()
    -> metrics='likes,dislikes,comments,shares'
    -> engagement_rate = (L+C+S) / views
    -> Viralite sinyali.

  HANGI VARYANT KULLANILDI:
    -> Pipeline sirasinda ExperimentManager.get_variant() ile secilir
    -> RegisterVideoStep'te analytics.db'ye yazilir
    -> Feedback loop buradan okuyup hangi varyantin ne kadar
      iyi performans gosterdigini hesaplar.

  YOUTUBE VERISI OLMADAN:
    -> Sadece proxy skor: log10(views) / 6
    -> Tum varyantlar ayni skoru alirsa, agirliklar DEGISMEZ.
    -> Yani su an agirliklar degisiyorsa, YouTube API CANLI.
""")

print("=" * 70)
