#!/usr/bin/env python3
"""Rename-aware backup sync: no duplicate folders or near-identical files."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fotoatlas.config import DEFAULTS, _deep_merge  # noqa: E402
from fotoatlas.sync import apply_backup_plan, build_backup_plan  # noqa: E402


def write(root, rel, data):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def main():
    with tempfile.TemporaryDirectory(prefix="fotoatlas-sync-rename-") as td:
        base = Path(td)
        source = base / "photos"
        target = base / "backup"
        library = base / "atlas"

        # Old folder name with less location info; newer Mac-named sibling is
        # already on the target. The old whole folder must be removed.
        write(source, "2025/20250701-Trip-Zurich/a.jpg", b"A" * 1000)
        write(target, "2025/20250701-Trip-Zurich/a.jpg", b"A" * 1000)
        write(target, "2025/20250701-Trip/old.jpg", b"B" * 500)

        # Renamed file in a common folder: metadata-only size change (900 vs
        # 1000 bytes) must move the target file, not copy the source file; the
        # moved file is then refreshed from the source (move + refresh), so
        # the backup ends up with the current content and no duplicate.
        write(source, "2025/Album/pic - Ort.jpg", b"C" * 1000)
        write(target, "2025/Album/pic.jpg", b"C" * 900)

        cfg = _deep_merge(DEFAULTS, {
            "photos_root": str(source),
            "library_dir": str(library),
            "backup": {"target_root": str(target), "mirror_globs": []},
        })
        plan = build_backup_plan(cfg, stamp="test")
        assert plan["summary"]["obsolete_dirs"] == 1, plan["summary"]
        assert plan["summary"]["renames"] == 1, plan["summary"]
        assert plan["summary"]["copies"] == 0, plan["summary"]
        assert plan["obsolete_dirs"][0]["dir"] == "2025/20250701-Trip"
        result = apply_backup_plan(plan)
        assert not result["errors"], result
        assert result["counts"].get("refreshed_after_rename") == 1, result["counts"]
        assert not (target / "2025/20250701-Trip").exists()
        assert (target / "2025/Album/pic - Ort.jpg").exists()
        assert (target / "2025/Album/pic - Ort.jpg").read_bytes() == b"C" * 1000
        assert not (target / "2025/Album/pic.jpg").exists()
        print("SYNC RENAME TEST OK")


if __name__ == "__main__":
    main()
