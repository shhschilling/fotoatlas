"""Unreferenced image previews and video proxies are removed on rebuild."""
import tempfile
import unittest
from pathlib import Path

from fotoatlas.mapbuild import prune_unused_previews


class PrunePreviewsTest(unittest.TestCase):
    def test_removes_only_unreferenced_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp)
            (lib / "previews" / "2025").mkdir(parents=True)
            (lib / "video_previews" / "2025").mkdir(parents=True)
            keep_img = lib / "previews" / "2025" / "keep.jpg"
            drop_img = lib / "previews" / "2025" / "drop.jpg"
            keep_vid = lib / "video_previews" / "2025" / "keep.mp4"
            drop_vid = lib / "video_previews" / "2025" / "drop.mp4"
            for path in (keep_img, drop_img, keep_vid, drop_vid):
                path.write_bytes(b"data")
            (lib / "previews" / "1999").mkdir()
            (lib / "previews" / "1999" / "old.jpg").write_bytes(b"old")
            years = {"2025": {"points": [
                [0, 0, "", 0, 0, "", "previews/2025/keep.jpg"],
                [0, 0, "", 0, 1, "", "video_previews/2025/keep.mp4"],
            ]}}
            removed = prune_unused_previews(years, lib)
            self.assertEqual(removed, 3)
            self.assertTrue(keep_img.exists())
            self.assertTrue(keep_vid.exists())
            self.assertFalse(drop_img.exists())
            self.assertFalse(drop_vid.exists())
            self.assertFalse((lib / "previews" / "1999").exists())

    def test_keeps_sync_conflict_copies_of_referenced_previews(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp)
            year = lib / "previews" / "2025"
            year.mkdir(parents=True)
            canonical = year / "keep.jpg"
            conflict = year / "keep.jpg (2026-12-30 10:00:00 +0000)"
            unrelated = year / "drop.jpg (2026-12-30 10:00:00 +0000)"
            for path in (canonical, conflict, unrelated):
                path.write_bytes(b"data")
            years = {"2025": {"points": [
                [0, 0, "", 0, 0, "", "previews/2025/keep.jpg"],
            ]}}
            removed = prune_unused_previews(years, lib)
            self.assertEqual(removed, 1)
            self.assertTrue(canonical.exists())
            self.assertTrue(conflict.exists())
            self.assertFalse(unrelated.exists())


if __name__ == "__main__":
    unittest.main()
