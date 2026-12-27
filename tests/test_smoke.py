#!/usr/bin/env python3
"""End-to-end smoke test for the generic Photo Atlas workflow."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(args, check=True):
    proc = subprocess.run(
        args, cwd=str(ROOT), capture_output=True, text=True, timeout=300
    )
    if check and proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr, file=sys.stderr)
        raise RuntimeError(f"command failed ({proc.returncode}): {' '.join(args)}")
    return proc.stdout


def exiftool_path():
    found = shutil.which("exiftool")
    if found:
        return found
    for path in (
        "/opt/homebrew/bin/exiftool",
        "/usr/local/bin/exiftool",
        r"C:\Program Files\ExifTool\exiftool.exe",
    ):
        if os.path.isfile(path):
            return path
    return None


def make_image(path, color, size=(640, 480)):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, "JPEG")


def set_meta(path, date, lat=None, lon=None):
    exe = exiftool_path()
    if not exe:
        raise RuntimeError("ExifTool is required for this smoke test")
    cmd = [
        exe, "-overwrite_original", "-q",
        f"-DateTimeOriginal={date}", f"-CreateDate={date}",
    ]
    if lat is not None and lon is not None:
        cmd += [
            f"-GPSLatitude={abs(lat)}", f"-GPSLatitudeRef={'N' if lat >= 0 else 'S'}",
            f"-GPSLongitude={abs(lon)}", f"-GPSLongitudeRef={'E' if lon >= 0 else 'W'}",
            "-GPSMapDatum=WGS-84",
        ]
    cmd.append(str(path))
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr or proc.stdout)


def main():
    if not exiftool_path():
        print("SKIP: ExifTool not installed")
        return 0
    try:
        import PIL  # noqa: F401
    except Exception:
        print("SKIP: Pillow not installed")
        return 0

    with tempfile.TemporaryDirectory(prefix="fotoatlas-smoke-") as td:
        base = Path(td)
        photos = base / "photos"
        lib = base / "atlas"
        backup = base / "backup"
        trip = photos / "2025" / "20250701-Norway"
        make_image(trip / "a.jpg", (30, 80, 160))
        make_image(trip / "b.jpg", (80, 120, 180))
        make_image(trip / "a2.jpg", (40, 100, 150))
        make_image(photos / "2025" / "20250702-Other" / "c.jpg", (60, 140, 90))
        make_image(photos / "2025" / "20250703-Rename" / "source_name.jpg", (140, 80, 60))
        make_image(photos / "2025" / "20250704-Unknown" / "d.jpg", (100, 100, 100))
        gps_trip = photos / "2025" / "20250705-GpsTrip"
        make_image(gps_trip / "e1.jpg", (50, 90, 140))
        make_image(gps_trip / "e2.jpg", (70, 110, 160))
        video_dir = trip / "WhatsApp" / "Videos"
        video_dir.mkdir(parents=True, exist_ok=True)
        make_image(video_dir / "clip-20250701-0001.jpg", (90, 130, 170))
        set_meta(video_dir / "clip-20250701-0001.jpg", "2025:07:01 12:04:00")
        set_meta(trip / "a.jpg", "2025:07:01 12:00:00", 60.0, 10.0)
        set_meta(trip / "a2.jpg", "2025:07:01 12:02:00", 60.005, 10.005)
        set_meta(trip / "b.jpg", "2025:07:01 12:05:00")
        set_meta(photos / "2025" / "20250702-Other" / "c.jpg", "2025:07:02 09:00:00")
        set_meta(photos / "2025" / "20250703-Rename" / "source_name.jpg", "2025:07:03 10:00:00", 47.0, 8.0)
        set_meta(photos / "2025" / "20250704-Unknown" / "d.jpg", "2025:07:04 11:00:00")
        set_meta(gps_trip / "e1.jpg", "2025:07:05 09:00:00", 61.0, 11.0)
        set_meta(gps_trip / "e2.jpg", "2025:07:05 09:30:00", 61.01, 11.01)
        (photos / "2025" / "changed.txt").write_text("old", encoding="utf-8")
        (trip / "track.gpx").write_text(
            """<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="Photo Atlas test" xmlns="http://www.topografix.com/GPX/1/1">
  <trk><name>Norway test track</name>
    <trkseg>
      <trkpt lat="60.00" lon="10.00"><time>2025-07-01T12:00:00Z</time></trkpt>
      <trkpt lat="60.01" lon="10.01"><time>2025-07-01T13:00:00Z</time></trkpt>
    </trkseg>
    <trkseg>
      <trkpt lat="60.02" lon="10.02"><time>2025-07-02T09:00:00Z</time></trkpt>
      <trkpt lat="60.03" lon="10.03"><time>2025-07-02T10:00:00Z</time></trkpt>
    </trkseg>
  </trk>
</gpx>
""",
            encoding="utf-8",
        )
        tracks = base / "tracks"
        tracks.mkdir(parents=True, exist_ok=True)
        (tracks / "rename.gpx").write_text(
            """<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="Photo Atlas test" xmlns="http://www.topografix.com/GPX/1/1">
  <rte><name>Rename test route</name>
    <rtept lat="47.00" lon="8.00"><time>2025-07-03T10:00:00Z</time></rtept>
    <rtept lat="47.01" lon="8.01"><time>2025-07-03T11:00:00Z</time></rtept>
  </rte>
</gpx>
""",
            encoding="utf-8",
        )

        cfg = {
            "title": "Smoke Test Atlas",
            "photos_root": str(photos),
            "library_dir": str(lib),
            "filters": {
                "top_level_allow_globs": ["2025"],
                "exclude_globs": ["**/Private/**"],
                "exclude_dir_names": [],
                "include_extensions": [],
                "skip_screenshots": True,
            },
            "places": {
                "ignore_names": ["Test Person"],
                "manual": {
                    "Manual Town": {
                        "aliases": ["Other"],
                        "lat": 1.0,
                        "lon": 2.0,
                        "radius_km": 5,
                        "confidence": "high",
                    }
                },
                "max_anchor_radius_km": 100,
                "allow_folder_name_anchors": True,
            },
            "previews": {"max_side": 320, "quality": 70, "fallback_roots": []},
            "video": {"fallback_roots": []},
            "map": {"helper_url": "", "show_approx_labels": True},
            "gpx": {
                "enabled": True,
                "roots": [],
                "mappings": [
                    {
                        "file": str(tracks / "rename.gpx"),
                        "year": "2025",
                        "album": "20250703-Rename",
                    }
                ],
                "max_gap_hours": 6,
            },
            "backup": {
                "target_root": str(backup),
                "mirror_globs": ["2025/20250701-Norway/**"],
                "exclude_globs": [],
                "exclude_dir_names": [],
                "archive_conflicts": True,
                "archive_dir": "_smartsync_conflicts",
            },
            "approximate_gps": {
                "marker": "APPROXIMATE - Test",
                "area": "Approximate location; not measured GPS",
            },
        }
        cfg_path = base / "config.json"
        cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

        # Pipeline
        run([sys.executable, "-m", "fotoatlas", "-c", str(cfg_path), "update", "--workers", "2"])
        points = json.loads((lib / "data" / "photo_points.json").read_text(encoding="utf-8"))
        assert len(points["points"]) == 5, points["status"]
        assert len(points["approx_points"]) == 3, [p["path"] for p in points["approx_points"]]
        methods = sorted(p.get("method") for p in points["approx_points"])
        assert methods == ["manual-place", "same-album-date", "same-date"], methods
        video_point = [p for p in points["approx_points"] if p["path"].endswith("clip-20250701-0001.jpg")][0]
        assert abs(video_point["lat"] - 60.0025) < 0.01, video_point
        assert abs(video_point["lon"] - 10.0025) < 0.01, video_point
        assert len(points["unlocated"]) == 1, points["unlocated"]
        assert (lib / "index.html").is_file()
        assert (lib / "all-years.html").is_file()
        assert (lib / "site" / "index.html").is_file()
        assert (lib / "by-year" / "2025.html").is_file()
        assert (lib / "offline_basemap.js").is_file()
        assert not list((lib / "previews").rglob("*.jpg")) == []
        travel = json.loads((lib / "data" / "travel_data.json").read_text(encoding="utf-8"))
        assert travel["years"]["2025"]["count"] == 8, travel["summary"]
        albums = travel["years"]["2025"]["albums"]
        routed = [a for a in albums if a.get("routes")]
        assert len(routed) == 2, [(a["name"], a.get("routes")) for a in albums]
        norway = [a for a in routed if a["name"] == "20250701-Norway"][0]
        rename = [a for a in routed if a["name"] == "20250703-Rename"][0]
        segments = norway["routes"][0]["segments"]
        assert len(segments) == 2, segments
        assert all(len(s["points"]) == 2 for s in segments)
        assert len(rename["routes"]) == 1
        assert len(rename["routes"][0]["segments"]) == 1
        assert not norway.get("photo_routes"), norway.get("photo_routes")
        gps_album = [a for a in albums if a["name"] == "20250705-GpsTrip"][0]
        assert not gps_album.get("routes"), gps_album.get("routes")
        assert gps_album.get("photo_routes"), gps_album
        assert len(gps_album["photo_routes"][0]["segments"]) == 1
        assert len(gps_album["photo_routes"][0]["segments"][0]["points"]) == 2
        other = [a for a in albums if a["name"] == "20250702-Other"][0]
        assert not other.get("routes"), other.get("routes")
        html_text = (lib / "site" / "index.html").read_text(encoding="utf-8")
        assert "window.TRAVEL_DATA" in html_text
        assert "/*__DATA_JS__*/" not in html_text
        dry = run([sys.executable, "-m", "fotoatlas", "-c", str(cfg_path), "write-approx-gps"])
        assert "would write approximate GPS to 3" in dry, dry

        # Backup sync: build a target, then add/rename/change files.
        shutil.copytree(photos, backup)
        extra = backup / "2025" / "20250701-Norway" / "extra.txt"
        extra.write_text("remove only in mirror region", encoding="utf-8")
        keep = backup / "2025" / "keep-me.txt"
        keep.write_text("keep target-only file outside mirror", encoding="utf-8")
        old_name = backup / "2025" / "20250703-Rename" / "old_name.jpg"
        os.rename(backup / "2025" / "20250703-Rename" / "source_name.jpg", old_name)
        source_mtime = (photos / "2025" / "20250703-Rename" / "source_name.jpg").stat()
        os.utime(old_name, ns=(source_mtime.st_atime_ns, source_mtime.st_mtime_ns))
        (photos / "2025" / "changed.txt").write_text("old plus new content", encoding="utf-8")

        run([sys.executable, "-m", "fotoatlas", "-c", str(cfg_path), "sync"])
        plans = sorted((lib / "data").glob("backup_plan_*.json"))
        assert plans, "no backup plan generated"
        plan_path = plans[-1]
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        assert plan["summary"]["deleted_files"] == 1, plan["summary"]
        assert plan["deletions"] == ["2025/20250701-Norway/extra.txt"], plan["deletions"]
        assert plan["summary"]["updates"] == 1, plan["summary"]
        assert plan["updates"][0]["path"] == "2025/changed.txt"
        assert plan["summary"]["renames"] == 1, plan["summary"]
        assert plan["renames"][0]["old"].endswith("old_name.jpg")
        assert plan["renames"][0]["new"].endswith("source_name.jpg")
        assert plan["summary"]["copies"] == 0, plan["summary"]

        run([sys.executable, "-m", "fotoatlas", "-c", str(cfg_path), "sync", "--apply", str(plan_path)])
        assert not extra.exists()
        assert keep.exists()
        assert (backup / "2025" / "20250703-Rename" / "source_name.jpg").exists()
        assert not old_name.exists()
        assert (backup / "2025" / "changed.txt").read_text(encoding="utf-8") == "old plus new content"
        archive = backup / "_smartsync_conflicts" / plan["stamp"] / "2025" / "changed.txt"
        assert archive.read_text(encoding="utf-8") == "old", archive
        assert (photos / "2025" / "changed.txt").read_text(encoding="utf-8") == "old plus new content"
        print("SMOKE TEST OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
