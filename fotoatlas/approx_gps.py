"""Optionally write approximate map locations as marked EXIF GPS.

The original photos are only changed when --apply is passed. ExifTool's
condition skips files that already contain real GPS tags.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .config import load_config
from .media import valid_coords

WRITABLE_EXTS = {
    ".jpg", ".jpeg", ".jpe", ".jfif", ".heic", ".heif", ".dng", ".rw2",
    ".png", ".tif", ".tiff",
}


def _exiftool():
    exe = shutil.which("exiftool")
    if exe:
        return exe
    for path in (
        "/opt/homebrew/bin/exiftool",
        "/usr/local/bin/exiftool",
        r"C:\Program Files\ExifTool\exiftool.exe",
    ):
        if os.path.isfile(path):
            return path
    raise RuntimeError("ExifTool not found")


def run_write_approx_gps(cfg, apply=False, limit=0, prefix=""):
    lib = Path(cfg["library_dir"])
    raw = json.loads((lib / "data" / "photo_points.json").read_text(encoding="utf-8"))
    root = Path(raw.get("source_root") or cfg["photos_root"])
    marker = cfg["approximate_gps"].get("marker") or "APPROXIMATE - Photo Atlas folder/date inference"
    area = cfg["approximate_gps"].get("area") or "Approximate location; not measured GPS"
    planned = []
    for p in raw.get("approx_points", []):
        path = p.get("path") or ""
        if p.get("kind") != "image" or not path:
            continue
        if prefix and not path.startswith(prefix.rstrip("/") + "/"):
            continue
        if os.path.splitext(path)[1].lower() not in WRITABLE_EXTS:
            continue
        coords = valid_coords(p.get("lat"), p.get("lon"))
        if not coords:
            continue
        source = root / path
        try:
            st = source.stat()
        except OSError:
            continue
        if getattr(st, "st_flags", 0) & 0x40000000:
            continue
        planned.append((p, coords))
    if limit:
        planned = planned[:limit]
    print(f"would write approximate GPS to {len(planned)} photo(s); apply={apply}", flush=True)
    if not apply:
        return {"apply": False, "would_write": len(planned), "written": 0}
    exe = _exiftool()
    written = 0
    failed = []
    with tempfile.TemporaryDirectory(prefix="fotoatlas-gps-") as td:
        csv_path = Path(td) / "updates.csv"
        with csv_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow([
                "SourceFile", "GPSLatitude", "GPSLatitudeRef",
                "GPSLongitude", "GPSLongitudeRef", "GPSMapDatum",
                "GPSProcessingMethod", "GPSAreaInformation",
            ])
            for p, (lat, lon) in planned:
                writer.writerow([
                    str(root / p["path"]), f"{abs(lat):.7f}",
                    "N" if lat >= 0 else "S", f"{abs(lon):.7f}",
                    "E" if lon >= 0 else "W", "WGS-84", marker, area,
                ])
        cmd = [
            exe, f"-csv={csv_path}", "-P", "-overwrite_original", "-q",
            "-if", "not $GPSLatitude and not $GPSLongitude",
        ] + [str(root / p["path"]) for p, _ in planned]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode == 0:
            written = len(planned)
        else:
            failed.append({
                "returncode": proc.returncode,
                "stderr": (proc.stderr or "")[-1000:],
                "stdout": (proc.stdout or "")[-1000:],
            })
    return {"apply": True, "would_write": len(planned), "written": written, "failed": failed}
