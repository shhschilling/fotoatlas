"""Exercise the public update script using isolated settings and a synthetic photo."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from shutil import which

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


class UpdateOptions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cwd = Path(temp.name).resolve()
        self.config = self.cwd / "settings.json"
        self.out = self.cwd / "My Atlas"
        album = self.cwd / "My Photos" / "2025" / "20250710-Schweiz-Zuerich"
        album.mkdir(parents=True)
        Image.new("RGB", (80, 50), "blue").save(album / "example.jpg")

    def call(self, *flags, ok=True):
        cmd = [str(ROOT / "update.sh")] if os.name != "nt" else [sys.executable, str(ROOT / "update.py")]
        proc = subprocess.run(
            [*cmd, *flags], cwd=self.cwd, capture_output=True, text=True, timeout=90,
            env=dict(os.environ, FOTOATLAS_CONFIG=str(self.config), FOTOATLAS_PYTHON=sys.executable),
        )
        self.assertEqual(proc.returncode == 0, ok, proc.stdout + proc.stderr)
        return proc.stdout + proc.stderr

    def located(self):
        return json.loads((self.out / "data" / "photo_points.json").read_text())["approx_points"]

    def test_first_run_and_saved_settings(self):
        text = self.call("--photos", "My Photos", "--output", "My Atlas", "--geocode",
                         "--title", "Family trips", "--save")
        self.assertIn(str(self.out / "index.html"), text)
        self.assertTrue((self.out / "index.html").exists())
        self.assertEqual(self.located()[0]["location_label"], "Zürich")
        saved = self.config.read_bytes()
        self.call("--no-geocode")
        self.assertEqual(self.located(), [])
        self.assertEqual(self.config.read_bytes(), saved)
        self.call()
        self.assertEqual(self.located()[0]["method"], "folder-geocode")

    def test_without_save_and_backup_plan(self):
        backup = self.cwd / "Extra Disk"
        backup.mkdir()
        self.call("--photos", "My Photos", "--output", "My Atlas",
                  "--backup-dir", "Extra Disk", "--backup")
        self.assertFalse(self.config.exists())
        self.assertEqual(self.located(), [])
        self.assertTrue(list((self.out / "data").glob("backup_plan_*.json")))
        self.assertFalse(list(backup.iterdir()))

    def test_advanced_settings_preserved(self):
        old = {"photos_root": "My Photos", "library_dir": "My Atlas",
               "places": {"ignore_names": ["Example"]}, "backup": {"mirror_globs": ["2025"]}}
        self.config.write_text(json.dumps(old))
        self.call("--geocode", "--save")
        old["places"]["geocode"] = {"enabled": True}
        self.assertEqual(json.loads(self.config.read_text()), old)

    def test_help_and_invalid_flags(self):
        self.assertIn("--geocode", self.call("--help"))
        self.call("--geocode", "--no-geocode", ok=False)
        self.call("--photos", "Nonexistent", "--save", ok=False)
        self.assertFalse(self.config.exists())

    @unittest.skipUnless(which("pwsh"), "PowerShell unavailable")
    def test_powershell(self):
        subprocess.run(["pwsh", "-NoProfile", "-File", str(ROOT / "update.ps1"),
                        "-Photos", "My Photos", "-Output", "My Atlas", "-Geocode", "-Save"],
                       cwd=self.cwd, check=True, timeout=90,
                       env=dict(os.environ, FOTOATLAS_CONFIG=str(self.config),
                                FOTOATLAS_PYTHON=sys.executable))
        self.assertEqual(self.located()[0]["location_label"], "Zürich")
        self.assertTrue(self.config.exists())


if __name__ == "__main__":
    unittest.main()
