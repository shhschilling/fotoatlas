"""Metadata extraction for images and videos.

Generic subset of the extraction logic used in the original workflow:
Pillow (images), ExifTool (optional, cross-platform), and macOS mdls as an
optional fallback where available.
Online-only placeholders are never opened by the caller.
"""
from __future__ import annotations

import json
import os
import plistlib
import re
import shutil
import subprocess
from datetime import datetime

try:
    from PIL import Image
except Exception:  # Pillow is optional for metadata extraction
    Image = None

MDLS_FIRST_EXTS = {
    ".heic", ".heif", ".dng", ".rw2", ".nef", ".cr2", ".cr3", ".arw",
    ".orf", ".raf", ".pef", ".srw", ".mpo", ".tif", ".tiff",
}
VIDEO_EXTS = {
    ".mp4", ".mov", ".m4v", ".3gp", ".3g2", ".mts", ".avi", ".mkv",
    ".webm", ".wmv", ".flv", ".mpg", ".mpeg", ".ts",
}


def _exiftool_path():
    found = shutil.which("exiftool")
    if found:
        return found
    for candidate in (
        "/opt/homebrew/bin/exiftool",
        "/usr/local/bin/exiftool",
        r"C:\Program Files\ExifTool\exiftool.exe",
    ):
        if os.path.isfile(candidate):
            return candidate
    return None


def _clean(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", "ignore").strip("\x00 ")
    if value is None:
        return ""
    return str(value).strip("\x00 ")


def valid_coords(lat, lon):
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    if abs(lat) < 1e-9 and abs(lon) < 1e-9:
        return None
    return lat, lon


def parse_datetime(text):
    if not text:
        return None
    text = _clean(text)
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text[:19], fmt)
        except ValueError:
            pass
    return None


def _rational_to_float(value):
    if isinstance(value, (tuple, list)):
        if len(value) == 2 and all(isinstance(v, int) for v in value):
            return value[0] / value[1]
        return float(value[0])
    return float(value)


def _dms_to_degrees(value):
    parts = [_rational_to_float(v) for v in value]
    if not parts:
        return float("nan")
    return parts[0] + (parts[1] if len(parts) > 1 else 0.0) / 60.0 + (
        parts[2] if len(parts) > 2 else 0.0
    ) / 3600.0


def _empty():
    return {
        "lat": None, "lon": None, "dt": None, "make": "", "model": "",
        "gps_approx": False, "area": "",
    }


def read_with_pillow(path):
    out = _empty()
    if Image is None:
        return out
    with Image.open(path) as im:
        exif = im.getexif()
        if not exif:
            return out
        sub = {}
        gps = {}
        try:
            sub = exif.get_ifd(0x8769) or {}
        except Exception:
            pass
        try:
            gps = exif.get_ifd(0x8825) or {}
        except Exception:
            pass
        dt_text = sub.get(36867) or sub.get(36868) or exif.get(306) or ""
        out["dt"] = parse_datetime(dt_text)
        out["make"] = _clean(exif.get(271, ""))
        out["model"] = _clean(exif.get(272, ""))
        if gps and 2 in gps and 4 in gps:
            try:
                lat = _dms_to_degrees(gps[2])
                lon = _dms_to_degrees(gps[4])
                lat_ref = _clean(gps.get(1, "")).upper()
                lon_ref = _clean(gps.get(3, "")).upper()
                if lat_ref.startswith("S"):
                    lat = -lat
                if lon_ref.startswith("W"):
                    lon = -lon
                coords = valid_coords(lat, lon)
                if coords:
                    out["lat"], out["lon"] = coords
                marker = " ".join(
                    _clean(gps.get(k, "")) for k in (27, 28)
                )
                out["gps_approx"] = "approximate" in marker.casefold()
                out["area"] = _clean(gps.get(28, ""))
            except Exception:
                pass
    return out


def _exiftool_marker(path):
    exe = _exiftool_path()
    if not exe:
        return False, ""
    try:
        proc = subprocess.run(
            [exe, "-s3", "-GPSProcessingMethod", "-GPSAreaInformation", path],
            capture_output=True, text=True, timeout=15,
        )
        if proc.returncode == 0:
            text = proc.stdout or ""
            area = text.splitlines()[1] if len(text.splitlines()) > 1 else ""
            return "approximate" in text.casefold(), area.strip()
    except Exception:
        pass
    return False, ""


def read_with_mdls(path):
    out = _empty()
    try:
        proc = subprocess.run(
            [
                "/usr/bin/mdls", "-plist", "-",
                "-name", "kMDItemLatitude",
                "-name", "kMDItemLongitude",
                "-name", "kMDItemContentCreationDate",
                "-name", "kMDItemAcquisitionMake",
                "-name", "kMDItemAcquisitionModel",
                path,
            ],
            capture_output=True, timeout=15,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return out
        data = plistlib.loads(proc.stdout)
    except Exception:
        return out
    lat, lon = data.get("kMDItemLatitude"), data.get("kMDItemLongitude")
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
        coords = valid_coords(lat, lon)
        if coords:
            out["lat"], out["lon"] = coords
            marker, area = _exiftool_marker(path)
            out["gps_approx"] = marker
            out["area"] = area
    dt = data.get("kMDItemContentCreationDate")
    if isinstance(dt, datetime):
        out["dt"] = dt.replace(tzinfo=None)
    out["make"] = _clean(data.get("kMDItemAcquisitionMake", ""))
    out["model"] = _clean(data.get("kMDItemAcquisitionModel", ""))
    return out


def read_with_exiftool(path):
    """Read date/GPS/make/model in one ExifTool JSON call."""
    out = _empty()
    exe = _exiftool_path()
    if not exe:
        return out
    try:
        proc = subprocess.run(
            [
                exe, "-j", "-n",
                "-DateTimeOriginal", "-CreateDate",
                "-GPSLatitude", "-GPSLongitude",
                "-GPSLatitudeRef", "-GPSLongitudeRef",
                "-Make", "-Model",
                "-GPSProcessingMethod", "-GPSAreaInformation",
                path,
            ],
            capture_output=True, text=True, timeout=30,
        )
        if proc.returncode != 0 or not (proc.stdout or "").strip():
            return out
        data = json.loads(proc.stdout)[0]
    except Exception:
        return out
    out["dt"] = parse_datetime(data.get("DateTimeOriginal") or data.get("CreateDate"))
    out["make"] = _clean(data.get("Make", ""))
    out["model"] = _clean(data.get("Model", ""))
    lat, lon = data.get("GPSLatitude"), data.get("GPSLongitude")
    if lat is not None and lon is not None:
        try:
            lat, lon = float(lat), float(lon)
            if lat > 0 and str(data.get("GPSLatitudeRef", "")).upper().startswith("S"):
                lat = -lat
            if lon > 0 and str(data.get("GPSLongitudeRef", "")).upper().startswith("W"):
                lon = -lon
        except (TypeError, ValueError):
            pass
        coords = valid_coords(lat, lon)
        if coords:
            out["lat"], out["lon"] = coords
    marker = " ".join(str(data.get(k) or "") for k in ("GPSProcessingMethod", "GPSAreaInformation"))
    out["gps_approx"] = "approximate" in marker.casefold()
    out["area"] = _clean(data.get("GPSAreaInformation", ""))
    return out


def read_metadata(path, ext, kind):
    """Return metadata dict plus method/error keys."""
    ext = (ext or "").lower()
    errors = []
    candidates = []
    if kind == "image" and ext not in MDLS_FIRST_EXTS and Image is not None:
        candidates.append(("pillow", read_with_pillow))
    if os.path.isfile("/usr/bin/mdls"):
        candidates.append(("mdls", read_with_mdls))
    if _exiftool_path():
        candidates.append(("exiftool", read_with_exiftool))
    if kind == "image" and Image is not None and not any(
        c[0] == "pillow" for c in candidates
    ):
        candidates.append(("pillow", read_with_pillow))
    info = _empty()
    method = ""
    for name, func in candidates:
        try:
            got = func(path)
        except Exception as exc:
            errors.append(f"{name}: {type(exc).__name__}: {str(exc)[:100]}")
            continue
        # Merge missing fields from later readers.
        for key, value in got.items():
            if value not in (None, "", False) and info.get(key) in (None, "", False):
                info[key] = value
        if not method and (got.get("dt") or got.get("lat") is not None):
            method = name
        if info.get("dt") and info.get("lat") is not None:
            break
    info["method"] = method
    info["error"] = "; ".join(errors)[:240] if errors and not method else ""
    return info
