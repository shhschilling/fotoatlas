"""Caching and idempotency tests for the generic Photo Atlas workflow."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from PIL import Image

from fotoatlas import cache
from fotoatlas.previews import make_one
from fotoatlas.snapshot import snapshot_fingerprint

ROOT = Path(__file__).resolve().parents[1]


class IdempotencyTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.photos = self.base / "photos"
        self.lib = self.base / "atlas"
        self.album = self.photos / "2025" / "20250710-Schweiz-Zuerich"
        self.album.mkdir(parents=True)
        Image.new("RGB", (120, 80), "blue").save(self.album / "example.jpg")
        self.config = self.base / "config.json"
        self.cfg = {
            "title": "Idempotency test",
            "photos_root": str(self.photos),
            "library_dir": str(self.lib),
            "places": {
                "manual": {
                    "Zürich": {
                        "aliases": ["Zuerich"],
                        "lat": 47.37,
                        "lon": 8.54,
                        "radius_km": 5,
                        "confidence": "high",
                    }
                }
            },
            "previews": {"max_side": 320, "quality": 70},
        }
        self.write_config()

    def write_config(self):
        self.config.write_text(json.dumps(self.cfg, indent=2), encoding="utf-8")

    def update(self):
        proc = subprocess.run(
            [sys.executable, "-m", "fotoatlas", "-c", str(self.config), "update", "--workers", "1"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc.stdout + proc.stderr

    def snapshots(self):
        return sorted((self.lib / "data" / "snapshots").glob("*.json"))

    def test_second_update_writes_nothing(self):
        first = self.update()
        self.assertIn('"unchanged": false', first)
        travel_before = json.loads((self.lib / "data" / "travel_data.json").read_text(encoding="utf-8"))
        year = next(iter(travel_before["years"]))
        pages = [
            self.lib / "index.html",
            self.lib / "all-years.html",
            self.lib / "site" / "index.html",
            self.lib / "by-year" / f"{year}.html",
            self.lib / "data" / "travel_data.json",
            self.lib / "data" / "photo_points.json",
            self.lib / "data" / "build_cache.json",
        ]
        previews = list((self.lib / "previews").rglob("*.jpg"))
        self.assertTrue(previews)
        tracked = pages + previews
        before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in tracked}
        snapshot_files = self.snapshots()
        self.assertEqual(len(snapshot_files), 1)

        second = self.update()

        self.assertIn('"unchanged": true', second)
        self.assertIn('"cached": true', second)
        self.assertEqual(self.snapshots(), snapshot_files)
        for path, (mtime, content) in before.items():
            self.assertEqual(path.stat().st_mtime_ns, mtime, f"rewritten: {path}")
            self.assertEqual(path.read_bytes(), content, f"content changed: {path}")
        travel_after = json.loads((self.lib / "data" / "travel_data.json").read_text(encoding="utf-8"))
        self.assertEqual(travel_after["generated"], travel_before["generated"])
        self.assertEqual(travel_after["years"][year]["count"], 1)

    def test_new_photo_invalidates_cache(self):
        self.update()
        first_snapshots = len(self.snapshots())
        first_cache = json.loads((self.lib / "data" / "build_cache.json").read_text(encoding="utf-8"))
        first_page_mtime = (self.lib / "index.html").stat().st_mtime_ns

        Image.new("RGB", (120, 80), "red").save(self.album / "second.jpg")
        out = self.update()

        self.assertIn('"unchanged": false', out)
        self.assertEqual(len(self.snapshots()), first_snapshots + 1)
        second = json.loads((self.lib / "data" / "travel_data.json").read_text(encoding="utf-8"))
        self.assertEqual(sum(y["count"] for y in second["years"].values()), 2)
        second_cache = json.loads((self.lib / "data" / "build_cache.json").read_text(encoding="utf-8"))
        self.assertNotEqual(second_cache["key"], first_cache["key"])
        self.assertNotEqual((self.lib / "index.html").stat().st_mtime_ns, first_page_mtime)
        self.assertEqual(len(list((self.lib / "previews").rglob("*.jpg"))), 2)

    def test_config_change_invalidates_scan_but_snapshot_is_reused(self):
        self.update()
        snapshot_files = self.snapshots()
        first_mtime = (self.lib / "data" / "photo_points.json").stat().st_mtime_ns
        self.cfg["places"]["manual"]["Zürich"]["lat"] = 47.38
        self.write_config()
        out = self.update()
        self.assertIn('"unchanged": true', out)  # media list unchanged
        self.assertEqual(self.snapshots(), snapshot_files)
        points = json.loads((self.lib / "data" / "photo_points.json").read_text(encoding="utf-8"))
        self.assertAlmostEqual(points["approx_points"][0]["lat"], 47.38, places=5)
        self.assertNotEqual(
            (self.lib / "data" / "photo_points.json").stat().st_mtime_ns, first_mtime
        )

    def test_snapshot_fingerprint_ignores_scan_timestamp(self):
        files = [{"path": "2025/a.jpg", "size": 10, "mtime_ns": 1, "dataless": False}]
        self.assertEqual(snapshot_fingerprint(files), snapshot_fingerprint(list(files)))

    def test_write_if_changed_keeps_mtime(self):
        path = self.base / "out.txt"
        self.assertTrue(cache.write_if_changed(path, "hello"))
        mtime = path.stat().st_mtime_ns
        self.assertFalse(cache.write_if_changed(path, "hello"))
        self.assertEqual(path.stat().st_mtime_ns, mtime)
        self.assertTrue(cache.write_if_changed(path, "world"))
        self.assertEqual(path.read_text(encoding="utf-8"), "world")

    def test_sync_conflict_copy_is_recognized(self):
        folder = self.base / "artifacts"
        folder.mkdir()
        canonical = folder / "abc.jpg"
        conflict = folder / "abc.jpg (2026-12-30 10:00:00 +0000)"
        conflict.write_bytes(b"x" * 2000)
        self.assertEqual(cache.existing_artifact(canonical), conflict)
        self.assertTrue(cache.is_conflict_copy_name(conflict.name, canonical.name))
        self.assertEqual(cache.conflict_canonical_name(conflict.name), canonical.name)
        self.assertEqual(cache.existing_artifact(folder / "missing.jpg"), None)

    def test_previews_skip_sync_conflict_copy(self):
        preview = self.base / "p" / "abc.jpg"
        preview.parent.mkdir()
        conflict = preview.parent / "abc.jpg (2026-12-30 10:00:00 +0000)"
        conflict.write_bytes(b"x" * 2000)
        status, size, err = make_one((str(self.album / "example.jpg"), str(preview), 320, 70))
        self.assertEqual(status, "skipped")
        self.assertIsNone(err)
        self.assertGreater(size, 500)


if __name__ == "__main__":
    unittest.main()
