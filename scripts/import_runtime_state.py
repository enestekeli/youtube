#!/usr/bin/env python3
"""Import portable runtime state archive into project root."""

from __future__ import annotations

import argparse
import shutil
import tarfile
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _safe_extractall(tar: tarfile.TarFile, dest: Path) -> None:
    """Extract tar members while defending against path traversal and symlink attacks.

    Two attack vectors are addressed:

    1. Path traversal via member.name — e.g. '../../etc/cron.d/payload'.
       Detected by resolving the destination and checking containment with
       Path.is_relative_to() (cross-platform; avoids the str + "/" trick that
       breaks on Windows where Path.resolve() uses backslashes).

    2. Symlink / hardlink members — a tar can contain a symlink inside tmpdir
       that points outside it.  A subsequent shutil.copy2() would follow the
       link and read/overwrite external files.  We reject all link members
       outright because legitimate runtime-state archives (.env, *.db, *.json)
       never need symlinks.
    """
    dest_resolved = dest.resolve()
    for member in tar.getmembers():
        # Reject symlinks and hardlinks before any path check
        if member.issym() or member.islnk():
            raise ValueError(
                f"Symlink/hardlink members are not permitted in runtime-state archives: "
                f"{member.name!r} -> {member.linkname!r}"
            )

        # Reject paths that escape the destination directory (cross-platform)
        # Path.relative_to() raises ValueError if not contained — works on Python 3.6+
        # (is_relative_to() was added in 3.9 and is not available on 3.8)
        member_dest = (dest / member.name).resolve()
        try:
            member_dest.relative_to(dest_resolved)
        except ValueError:
            raise ValueError(
                f"Unsafe path in archive (path traversal attempt): {member.name!r}"
            )

        tar.extract(member, dest, set_attrs=False)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path, help="Path to runtime_state_*.tar.gz")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing files")
    args = parser.parse_args()

    archive = args.archive.resolve()
    if not archive.exists():
        print(f"[FAIL] Archive not found: {archive}")
        return 1

    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp).resolve()
        with tarfile.open(archive, "r:gz") as tar:
            _safe_extractall(tar, tmpdir)

        for extracted in sorted(tmpdir.rglob("*")):
            if extracted.is_dir():
                continue
            rel = extracted.relative_to(tmpdir)
            dst = ROOT / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists() and not args.overwrite:
                print(f"[SKIP] Exists: {rel}")
                continue
            shutil.copy2(extracted, dst)
            print(f"[OK] Restored: {rel}")

    print("[OK] Runtime state import complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
