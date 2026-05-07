import sys, os, re, json
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import sqlite3
from pathlib import Path

# 1. Analytics db - son 50 film
db = Path("analytics.db")
conn = sqlite3.connect(str(db))
conn.row_factory = sqlite3.Row

rows = conn.execute("""
    SELECT movie_title, metadata_title, hook_variant, thumbnail_variant, title_variant, youtube_video_id
    FROM videos ORDER BY id DESC LIMIT 50
""").fetchall()
conn.close()

print("=" * 70)
print("SON 50 VIDEO - FILM ADLARI")
print("=" * 70)
for i, r in enumerate(rows[:15]):
    print(f"{i+1:2}. {r['movie_title'] or '?':30} Hook={r['hook_variant'] or '-':20} YT={r['youtube_video_id'] or '-'}")
print(f"... (toplam {len(rows)})")

# 2. Log analizi - klip secimi vs film eslesmesi
log_path = Path("logs/pipeline.log")
if not log_path.exists():
    print("\nlogs/pipeline.log bulunamadi!")
    exit()

log = log_path.read_text(encoding="utf-8", errors="replace")

# Her pipeline run'i icin: hangi film icin klip aradi, ne buldu?
# Pattern: "Movie title resolved to: 'X'"
# Pattern: "Selected clip.*: Y"  
# Pattern: "Found clean clip.*: Z"

print("\n" + "=" * 70)
print("KLIP SECIMI vs FILM UYUMSUZLUK ANALIZI")
print("=" * 70)

# Collect all clip selection events
events = []
for match in re.finditer(r"Movie title resolved to: '([^']+)'\s+.*source: '([^']+)'", log, re.MULTILINE):
    events.append(("resolved", match.group(1), match.group(2)))

for match in re.finditer(r"Selected scored clip: (.+?) from @(\S+)", log):
    events.append(("scored", match.group(1).strip(), match.group(2)))

for match in re.finditer(r"Selected clip \(use-case\): (.+?) \(.*?youtu\.be/([A-Za-z0-9_-]+)\)", log):
    events.append(("selected", match.group(1).strip(), match.group(2)))

for match in re.finditer(r"Found clean clip.*?: https://youtu\.be/\S+ \((.+?)\)", log):
    events.append(("found", match.group(1).strip(), ""))

for match in re.finditer(r"Found official trailer via TMDB: (.+)", log):
    events.append(("trailer", match.group(1), ""))

# Now check for mismatches - when the movie_title in trivia is different from the clip title
# Pattern: "Generating viral trivia for: X"
# Then check what clip was selected before it
trivias = re.findall(r"Generating viral trivia for: (.+?) \(\d+", log)
clips = re.findall(r"Selected clip \(use-case\): (.+?) \(", log)

print(f"\nTrivia uretilen filmler (son 30):")
for t in trivias[-30:]:
    print(f"  Film: {t[:50]}")

print(f"\nSecilen klipler (son 30):")
for c in clips[-30:]:
    print(f"  Klip: {c[:60]}")

# Find the actual mismatch pattern
print("\n" + "=" * 70)
print("UYUMSUZLUK TESPITI")
print("=" * 70)

# Search for Ip Man / Spider-Man mismatch specifically
ipman_lines = [l for l in log.splitlines() if "ip man" in l.lower() or "spider" in l.lower()]
if ipman_lines:
    print("\nIp Man / Spider-Man loglari:")
    for l in ipman_lines[-20:]:
        print(f"  {l[:150]}")

# Check what movie_title was resolved vs what clip was selected
# Group by run - find resolved title and nearby selected clip
lines = log.splitlines()
mismatches = []
current_movie = None

for i, line in enumerate(lines):
    m = re.search(r"Movie title resolved to: '([^']+)'", line)
    if m:
        current_movie = m.group(1).lower()
    
    m2 = re.search(r"Selected (?:scored )?clip.*?: (.+?) \(", line)
    if m2 and current_movie:
        clip_title = m2.group(1).lower()
        # Simple check: does the movie name appear in the clip title?
        movie_words = set(current_movie.replace(":", "").split()) - {"the", "a", "an", "of", "and", "in", "to", "is"}
        if len(movie_words) > 2:
            match_count = sum(1 for w in movie_words if w in clip_title)
            if match_count == 0:
                mismatches.append((current_movie[:40], clip_title[:60]))

print(f"\nToplam uyumsuzluk: {len(mismatches)}")
if mismatches:
    print("Son 20 uyumsuz eslesme (film -> klip):")
    for movie, clip in mismatches[-20:]:
        print(f"  {movie:40} -> {clip}")
