#!/usr/bin/env python3
"""Export portable runtime state (.env, DBs, OAuth tokens, cookies) to a tar.gz archive."""

from __future__ import annotations

import argparse
import tarfile
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

DEFAULT_ITEMS = [
    ".env",
    "automation_registry.db",
    "analytics.db",
    "client_secret.json",
    "youtube_upload_token.json",
    "youtube_analytics_token.json",
    "config/facebook_cookies.json",
    "config/instagram_cookies.json",
    "config/tiktok_cookies.json",
    "config/tiktok_profile",
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=None, help="Output .tar.gz path")
    args = parser.parse_args()

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = args.output or (ROOT / "backups" / f"runtime_state_{ts}.tar.gz")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    added = 0
    with tarfile.open(out_path, "w:gz") as tar:
        for rel in DEFAULT_ITEMS:
            path = ROOT / rel
            if not path.exists():
                continue
            tar.add(path, arcname=rel)
            added += 1

    print(f"[OK] Exported runtime state: {out_path}")
    print(f"[INFO] Items added: {added}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
