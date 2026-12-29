"""Exercise opt-in geocoding against the actual map data without network access."""
import itertools
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from fotoatlas.config import DEFAULTS
from fotoatlas.infer import infer_approximate


class GeocodeTest(unittest.TestCase):
    def locate(self, folder, gps=(), **options):
        item = {"path": f"2025/{folder}/IMG_1234.jpg", "date": "2025-07-10"}
        places = {"geocode": {"enabled": True}, **options}
        approx, unresolved, stats = infer_approximate(gps, [item], {"places": places})
        self.assertEqual(len(approx) + len(unresolved), 1)
        return approx[0] if approx else None

    def test_disabled_by_default(self):
        example = Path(__file__).resolve().parents[1] / "config.example.json"
        with patch("fotoatlas.geocode._index") as index:
            for cfg in ({}, DEFAULTS, json.loads(example.read_text(encoding="utf-8"))):
                self.assertFalse(infer_approximate([], [{"path": "Zurich/a.jpg"}], cfg)[0])
            self.assertIsNone(self.locate("Zurich", geocode={"enabled": "false"}))
            index.assert_not_called()

    def test_zurich_variants(self):
        for name in ("Zurich-Schweiz", "Schweiz-Zuerich", "Zurich", "ZÜRICH",
                     "2025_07_10 - ZU\u0308RICH,   CH", "Trip_Zurich", "Zürich/Originals"):
            with self.subTest(name=name):
                point = self.locate(name)
                self.assertEqual(point["location_label"], "Zürich")
                self.assertEqual((point["lat"], point["lon"]), (47.367, 8.55))
                self.assertTrue(point["approx"])
                self.assertEqual(point["method"], "folder-geocode")

    def test_all_component_orders(self):
        for parts in itertools.permutations(["Baden", "Aargau", "Schweiz"]):
            with self.subTest(parts=parts):
                point = self.locate("20250710_" + "-".join(parts))
                self.assertEqual((point["lat"], point["lon"]), (47.473, 8.306))
        for name in ("Baden-Österreich", "Oesterreich Baden", "Austria, Baden"):
            self.assertEqual(self.locate(name)["lat"], 48.007)
        self.assertEqual(self.locate("20250710_CH_Aargau_Baden")["lat"], 47.473)

    def test_unresolved(self):
        for name in ("2025", "Baden", "Zürich-France", "Schweiz", "Trip", "Holiday",
                     "Bern-Zürich", "Zurichsee", "Randomxyz", "Switzerland-Zurich-France"):
            with self.subTest(name=name):
                self.assertIsNone(self.locate(name))
        self.assertIsNone(self.locate("CH-Zuerich", ignore_names=["Zürich"]))

    def test_multiword_names(self):
        for name in ("USA - New York City", "New York City, USA"):
            self.assertEqual(self.locate(name)["location_label"], "New York City")

    def test_existing_rules_take_priority(self):
        gps = [{"path": "2025/Zurich/a.jpg", "date": "2025-07-10", "lat": 45, "lon": 6}]
        with patch("fotoatlas.geocode._index") as index:
            self.assertEqual(self.locate("Zurich", gps)["method"], "same-date")
            manual = {"Zurich": {"lat": 45, "lon": 6}}
            self.assertEqual(self.locate("Zurich", manual=manual)["method"], "manual-place")
            index.assert_not_called()


if __name__ == "__main__":
    unittest.main()
