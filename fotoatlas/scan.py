"""Scan metadata from a frozen snapshot and infer conservative approximate places."""
from __future__ import annotations

import json
import os
import re
import time
from collections import Counter
from pathlib import Path

from . import cache
from .infer import infer_approximate
from .media import VIDEO_EXTS, read_metadata, valid_coords
from .snapshot import latest_snapshot, snapshot_fingerprint

SF_DATALESS = 0x40000000
SCAN_CACHE_VERSION = 1


def _scan_cache_key(payload, cfg):
    """Content fingerprint of the frozen snapshot plus inference settings."""
    relevant = {
        "photos_root": cfg.get("photos_root"),
        "library_dir": cfg.get("library_dir"),
        "filters": cfg.get("filters"),
        "places": cfg.get("places"),
    }
    return cache.digest({
        "version": SCAN_CACHE_VERSION,
        "source_root": payload.get("source_root") or cfg.get("photos_root"),
        "snapshot": snapshot_fingerprint(payload.get("files", [])),
        "config": relevant,
    })


def _summary_from_output(output):
    return {
        "files": output.get("total_files_considered", 0),
        "gps_points": len(output.get("points", [])),
        "approx_points": len(output.get("approx_points", [])),
        "unlocated": len(output.get("unlocated", [])),
        "status": output.get("status", {}),
        "inference": output.get("inference", {}),
    }


def fallback_year_from_path(rel):
    parts = rel.replace("\\", "/").split("/")
    dirs = "/".join(parts[:-1])
    base = parts[-1]
    m = re.search(r"(?<!\d)((?:19|20)\d{2})(?:0[1-9]|1[0-2])(?!\d)", dirs)
    if m:
        return int(m.group(1))
    m = re.search(r"(?<!\d)((?:19|20)\d{2})(?!\d)", dirs)
    if m:
        return int(m.group(1))
    m = re.search(r"(?<!\d)((?:19|20)\d{2})(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?!\d)", base)
    if m:
        return int(m.group(1))
    m = re.search(r"(?<!\d)((?:19|20)\d{2})[-_.](?:0[1-9]|1[0-2])[-_.](?:0[1-9]|[12]\d|3[01])(?!\d)", base)
    if m:
        return int(m.group(1))
    return None


def fallback_date_from_path(rel):
    from datetime import datetime
    text = rel.replace("\\", "/")
    for pattern, fmt in (
        (r"(?<!\d)((?:19|20)\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)", "%Y%m%d"),
        (r"(?<!\d)((?:19|20)\d{2})[-_.](0[1-9]|1[0-2])[-_.](0[1-9]|[12]\d|3[01])(?!\d)", "%Y-%m-%d"),
    ):
        m = re.search(pattern, text)
        if m:
            try:
                return datetime.strptime("-".join(m.groups()) if fmt == "%Y-%m-%d" else "".join(m.groups()), fmt)
            except ValueError:
                pass
    return None


def fallback_media_date(rel):
    dt = fallback_date_from_path(rel)
    if dt is None:
        return None
    folder_year = fallback_year_from_path(rel)
    if folder_year is not None and dt.year != folder_year:
        return None
    return dt


def run_scan(cfg, snapshot=None):
    lib = Path(cfg["library_dir"])
    snap_path = Path(snapshot) if snapshot else latest_snapshot(lib)
    payload = json.loads(snap_path.read_text(encoding="utf-8"))
    root = Path(payload.get("source_root") or cfg["photos_root"])
    out = lib / "data" / "photo_points.json"
    cache_key = _scan_cache_key(payload, cfg)
    try:
        cached = json.loads(out.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cached = None
    if isinstance(cached, dict) and cached.get("cache_key") == cache_key:
        summary = _summary_from_output(cached)
        summary["cached"] = True
        print(json.dumps(summary, ensure_ascii=False), flush=True)
        return summary
    status = Counter()
    points = []
    unlocated = []
    embedded_approx = []
    for rec in payload.get("files", []):
        rel = rec["path"]
        ext = os.path.splitext(rel)[1].lower()
        kind = "video" if ext in VIDEO_EXTS else "image"
        year_fallback = fallback_year_from_path(rel)
        base = {
            "path": rel,
            "kind": kind,
            "size": rec.get("size"),
            "method": "",
            "dataless": bool(rec.get("dataless")),
        }
        if rec.get("dataless"):
            base.update({
                "year": year_fallback, "date": "", "lat": None, "lon": None,
                "location_source": "dataless",
            })
            unlocated.append(base)
            status["dataless"] += 1
            continue
        info = read_metadata(str(root / rel), ext, kind)
        dt = info.get("dt")
        if dt is not None and dt.year == 1980:
            dt = fallback_date_from_path(rel)
            if dt is not None and dt.year == 1980:
                dt = None
        elif dt is None:
            dt = fallback_media_date(rel)
        year = dt.year if dt else year_fallback
        if year is None:
            status["no_year_or_date"] += 1
            continue
        record = dict(base)
        record.update({
            "year": int(year),
            "date": dt.strftime("%Y-%m-%dT%H:%M:%S") if dt else "",
            "make": info.get("make") or "",
            "model": info.get("model") or "",
            "method": info.get("method") or "",
        })
        coords = valid_coords(info.get("lat"), info.get("lon"))
        if coords and not info.get("gps_approx"):
            record.update({
                "lat": round(coords[0], 6),
                "lon": round(coords[1], 6),
                "approx": False,
                "location_source": "exif-gps",
                "location_label": info.get("area") or "",
            })
            points.append(record)
            status["gps"] += 1
        elif coords and info.get("gps_approx"):
            record.update({
                "lat": round(coords[0], 6),
                "lon": round(coords[1], 6),
                "approx": True,
                "method": "embedded-approximate",
                "location_source": "embedded-approximate",
                "location_label": info.get("area") or "",
                "location_confidence": "low",
                "radius_km": 25,
            })
            embedded_approx.append(record)
            status["embedded_approximate"] += 1
        else:
            if info.get("error"):
                record["metadata_error"] = info["error"]
                status["metadata_error"] += 1
            unlocated.append(record)
            status["no_gps"] += 1
    approx, unresolved, infer_stats = infer_approximate(points, unlocated, cfg)
    approx.extend(embedded_approx)
    points.sort(key=lambda p: (p.get("year") or 0, p.get("date") or "", p["path"]))
    approx.sort(key=lambda p: (p.get("year") or 0, p.get("date") or "", p["path"]))
    output = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "cache_key": cache_key,
        "source_root": str(root),
        "snapshot": str(snap_path),
        "total_files_considered": len(payload.get("files", [])),
        "status": dict(status),
        "points": points,
        "approx_points": approx,
        "unlocated": unresolved,
        "inference": infer_stats,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    cache.write_if_changed(
        out, json.dumps(output, ensure_ascii=False, separators=(",", ":"))
    )
    summary = {
        "files": len(payload.get("files", [])),
        "gps_points": len(points),
        "approx_points": len(approx),
        "unlocated": len(unresolved),
        "status": dict(status),
        "inference": infer_stats,
    }
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return summary
