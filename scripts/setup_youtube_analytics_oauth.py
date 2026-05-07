"""
Standalone YouTube Analytics OAuth setup.

Purpose:
- Open Google consent screen once
- Save Analytics OAuth token to youtube_analytics_token.json (or legacy token.json fallback)

Usage:
    python scripts/setup_youtube_analytics_oauth.py
"""

from __future__ import annotations

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
for p in (ROOT, SRC):
    p_str = str(p)
    if p_str not in sys.path:
        sys.path.insert(0, p_str)

from modules.analytics_client import YouTubeAnalyticsClient  # noqa: E402


def main() -> int:
    client = YouTubeAnalyticsClient()

    print("YouTube Analytics OAuth setup basliyor...")
    print(f"Client secrets: {client.secrets_file}")
    print(f"Token hedefi : {client.token_file}")

    ok = client.authenticate()
    if not ok:
        print("OAuth kurulumu basarisiz oldu.")
        return 1

    channel_id = None
    try:
        channel_id = client.get_channel_id()
    except Exception:
        channel_id = None

    print("OAuth tamamlandi, token kaydedildi.")
    if channel_id:
        print(f"Yetkili kanal ID: {channel_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
