#!/usr/bin/env python3
"""
Production/server preflight checks for YT Automation.

Checks:
- Required files/dirs exist
- File-vs-directory conflicts (common Docker bind-mount issue)
- Critical runtime files exist (optionally auto-create placeholders with --fix)
- Basic dependency availability (ffmpeg/yt-dlp)
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

REQUIRED_FILES = [
    ROOT / ".env",
    ROOT / "Dockerfile",
    ROOT / "docker-compose.yml",
]

REQUIRED_DIRS = [
    ROOT / "config",
    ROOT / "data",
    ROOT / "outputs",
    ROOT / "logs",
    ROOT / "assets",
]

# Runtime files used by container bind mounts (must be regular files, not directories)
RUNTIME_FILES = [
    ROOT / "youtube_upload_token.json",
    ROOT / "youtube_analytics_token.json",
    ROOT / "automation_registry.db",
    ROOT / "analytics.db",
]


def _check_path_exists(path: Path, expected: str) -> list[str]:
    errors: list[str] = []
    if not path.exists():
        errors.append(f"missing {expected}: {path.name}")
        return errors
    if expected == "file" and not path.is_file():
        errors.append(f"expected file but found directory/other: {path.name}")
    if expected == "dir" and not path.is_dir():
        errors.append(f"expected directory but found file/other: {path.name}")
    return errors


def _ensure_file(path: Path) -> tuple[bool, str]:
    if path.exists():
        if path.is_dir():
            return False, f"{path.name} exists as directory (must be file)"
        return True, f"{path.name} already exists"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix == ".json":
            path.write_text("{}", encoding="utf-8")
        else:
            path.touch()
        return True, f"created placeholder file: {path.name}"
    except Exception as e:
        return False, f"failed to create {path.name}: {e}"


def _check_binary(name: str) -> str:
    return shutil.which(name) or ""


def _check_env_minimal() -> list[str]:
    env_path = ROOT / ".env"
    if not env_path.exists():
        return ["missing .env"]
    text = env_path.read_text(encoding="utf-8", errors="ignore")
    required_keys = [
        "OPENAI_API_KEY",
        "TMDB_API_KEY",
        "DEEPGRAM_API_KEY",
    ]
    warnings = []
    for key in required_keys:
        marker = f"{key}="
        if marker not in text:
            warnings.append(f".env missing key: {key}")
            continue
        value = next((line.split("=", 1)[1].strip() for line in text.splitlines() if line.startswith(marker)), "")
        if not value:
            warnings.append(f".env empty value: {key}")
    return warnings


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fix", action="store_true", help="Create placeholder runtime files if missing")
    args = parser.parse_args()

    errors: list[str] = []
    warnings: list[str] = []

    print(f"[INFO] Root: {ROOT}")

    for p in REQUIRED_FILES:
        errors.extend(_check_path_exists(p, "file"))
    for p in REQUIRED_DIRS:
        errors.extend(_check_path_exists(p, "dir"))

    # Runtime files are special: they may be missing initially, but if they exist as dirs it's an error.
    for p in RUNTIME_FILES:
        if p.exists() and not p.is_file():
            errors.append(f"runtime bind-mount path must be a file, but is directory: {p.name}")
        elif not p.exists():
            warnings.append(f"runtime file missing (will break Docker file bind mount unless created): {p.name}")

    warnings.extend(_check_env_minimal())

    for bin_name in ("ffmpeg", "yt-dlp"):
        if not _check_binary(bin_name):
            warnings.append(f"binary not found in PATH: {bin_name}")

    if args.fix:
        for p in RUNTIME_FILES:
            ok, msg = _ensure_file(p)
            (warnings if ok else errors).append(msg)

    if errors:
        print("[FAIL] Preflight errors:")
        for e in errors:
            print(f"  - {e}")

    if warnings:
        print("[WARN] Preflight warnings:")
        for w in warnings:
            print(f"  - {w}")

    if not errors and not warnings:
        print("[OK] Preflight checks passed cleanly.")
    elif not errors:
        print("[OK] Preflight checks passed (with warnings).")

    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
