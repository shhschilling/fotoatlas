"""GPX track import and trip association for the local map.

Routes are attached only to albums that have an explicit mapping or to albums
whose folder/name matches a discovered GPX file. Albums without GPX stay
route-free.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
import statistics
from datetime import datetime
from pathlib import Path

from .infer import compact, fold


def _local(tag):
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _parse_time(text):
    if not text:
        return None
    value = text.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _text_child(elem, name):
    for child in list(elem):
        if _local(child.tag) == name and child.text:
            return child.text.strip()
    return ""


def _split_by_day_or_gap(points, max_gap_hours):
    if not points:
        return []
    gaps = []
    timed = [p for p in points if p[2]]
    if timed:
        max_gap = max_gap_hours * 3600.0
        for a, b in zip(points, points[1:]):
            ta, tb = _parse_time(a[2]), _parse_time(b[2])
            if ta is None or tb is None:
                gaps.append(False)
                continue
            gap = (tb - ta).total_seconds()
            gaps.append(gap > max_gap or ta.date() != tb.date())
    else:
        gaps = [False] * (len(points) - 1)
    segments = []
    current = [points[0]]
    for i, point in enumerate(points[1:]):
        if gaps[i] and len(current) >= 2:
            segments.append(current)
            current = [point]
        else:
            current.append(point)
    if current:
        segments.append(current)
    return [s for s in segments if len(s) >= 2]


def parse_gpx(path, max_gap_hours=6.0):
    """Return a list of {name, source, segments:[{points:[[lat,lon,time]]}]]}."""
    tree = ET.parse(str(path))
    root = tree.getroot()
    routes = []

    for trk in root.iter():
        if _local(trk.tag) != "trk":
            continue
        name = _text_child(trk, "name") or Path(path).stem
        segments = []
        for seg in list(trk):
            if _local(seg.tag) != "trkseg":
                continue
            points = []
            for pt in list(seg):
                if _local(pt.tag) != "trkpt":
                    continue
                try:
                    lat = float(pt.attrib["lat"])
                    lon = float(pt.attrib["lon"])
                except (KeyError, TypeError, ValueError):
                    continue
                if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    continue
                points.append([round(lat, 6), round(lon, 6), _text_child(pt, "time")])
            segments.extend(_split_by_day_or_gap(points, max_gap_hours))
        if segments:
            routes.append({
                "name": name,
                "source": Path(path).name,
                "segments": [{"points": s} for s in segments],
            })
    for rte in root.iter():
        if _local(rte.tag) != "rte":
            continue
        name = _text_child(rte, "name") or Path(path).stem
        points = []
        for pt in list(rte):
            if _local(pt.tag) != "rtept":
                continue
            try:
                lat = float(pt.attrib["lat"])
                lon = float(pt.attrib["lon"])
            except (KeyError, ValueError):
                continue
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue
            points.append([round(lat, 6), round(lon, 6), _text_child(pt, "time")])
        segments = _split_by_day_or_gap(points, max_gap_hours)
        if segments:
            routes.append({
                "name": name,
                "source": Path(path).name,
                "segments": [{"points": s} for s in segments],
            })
    return routes


def derive_photo_routes(timed_points, max_gap_hours=6.0):
    """Build dashed fallback routes from dated, measured-GPS photo points.

    ``timed_points`` contains (ISO date/time, lat, lon) tuples. Points are
    ordered chronologically and split by calendar day and a maximum time gap.
    """
    rows = []
    for date_text, lat, lon in timed_points or []:
        if not date_text:
            continue
        parsed = _parse_time(str(date_text))
        if parsed is None:
            continue
        try:
            rows.append((parsed, str(date_text), float(lat), float(lon)))
        except (TypeError, ValueError):
            continue
    rows.sort(key=lambda r: (r[0], r[2], r[3]))
    segments = []
    current = []
    last_time = None
    for parsed, date_text, lat, lon in rows:
        if last_time is not None:
            gap = (parsed - last_time).total_seconds()
            if gap > max_gap_hours * 3600.0 or parsed.date() != last_time.date():
                if len(current) >= 2:
                    segments.append(current)
                current = []
        current.append([round(lat, 6), round(lon, 6), date_text])
        last_time = parsed
    if len(current) >= 2:
        segments.append(current)
    if not segments:
        return None
    return [{
        "name": "GPS photo sequence",
        "source": "photo-gps",
        "derived": True,
        "segments": [{"points": segment} for segment in segments],
    }]


def derive_daily_routes(timed_points, max_day_gap=3):
    """Connect one median approximate location per day across a trip album."""
    by_day = {}
    for date_text, lat, lon in timed_points or []:
        if not date_text:
            continue
        parsed = _parse_time(str(date_text))
        if parsed is None:
            continue
        try:
            by_day.setdefault(parsed.date().isoformat(), []).append((float(lat), float(lon)))
        except (TypeError, ValueError):
            continue
    days = sorted(by_day)
    if len(days) < 2:
        return None
    segments = []
    current = []
    previous_day = None
    for day in days:
        parsed_day = datetime.strptime(day, "%Y-%m-%d").date()
        if previous_day is not None and (parsed_day - previous_day).days > max_day_gap:
            if len(current) >= 2:
                segments.append(current)
            current = []
        coords = by_day[day]
        lat = statistics.median(p[0] for p in coords)
        lon = statistics.median(p[1] for p in coords)
        current.append([round(lat, 6), round(lon, 6), day + "T00:00:00"])
        previous_day = parsed_day
    if len(current) >= 2:
        segments.append(current)
    if not segments:
        return None
    return [{
        "name": "Approximate daily sequence",
        "source": "approx-days",
        "derived": True,
        "approximate": True,
        "segments": [{"points": segment} for segment in segments],
    }]


def _normalize(value):
    return compact(fold(value))


def _album_lookup(years):
    lookup = {}
    for year, ydata in years.items():
        for album in ydata.get("albums", []):
            lookup.setdefault(normalize_album(album.get("name", "")), []).append((str(year), album))
            lookup.setdefault(normalize_album(album.get("display", "")), []).append((str(year), album))
    return lookup


def normalize_album(value):
    return _normalize(value)


def _albums_inside_photos_root(path, photos_root):
    try:
        rel = Path(path).resolve().relative_to(Path(photos_root).resolve())
    except (ValueError, OSError):
        return None
    parts = rel.parts
    if len(parts) >= 3:
        year = parts[0] if len(parts[0]) == 4 and parts[0].isdigit() else None
        album = parts[1]
        return year, album
    return None


def attach_gpx_routes(cfg, years):
    """Parse GPX files and attach routes to matching albums in-place."""
    gpx_cfg = cfg.get("gpx") or {}
    if not gpx_cfg.get("enabled", True):
        return {"files": 0, "routes": 0, "albums": 0}
    photos_root = Path(cfg["photos_root"]).resolve()
    roots = gpx_cfg.get("roots") or [str(photos_root)]
    max_gap = float(gpx_cfg.get("max_gap_hours", 6.0))
    mapping_by_file = {}
    for item in gpx_cfg.get("mappings") or []:
        if not isinstance(item, dict) or not item.get("file"):
            continue
        path = Path(item["file"]).expanduser().resolve()
        mapping_by_file.setdefault(str(path), []).append(item)
    files = []
    for root_text in roots:
        root = Path(root_text).expanduser()
        if not root.is_dir():
            continue
        files.extend(sorted(root.rglob("*.gpx")))
    files.extend(Path(path) for path in mapping_by_file if Path(path).is_file())
    seen = set()
    lookup = _album_lookup(years)
    attached_routes = 0
    attached_albums = set()
    for path in sorted(set(files), key=lambda p: str(p)):
        path_text = str(path.resolve())
        if path_text in seen:
            continue
        seen.add(path_text)
        try:
            routes = parse_gpx(path, max_gap)
        except (ET.ParseError, OSError):
            continue
        if not routes:
            continue
        targets = []
        explicit = mapping_by_file.get(path_text) or []
        if explicit:
            for item in explicit:
                year_filter = str(item.get("year") or "")
                album_name = _normalize(item.get("album") or "")
                for year, album in lookup.get(album_name, []):
                    if not year_filter or year_filter == year:
                        targets.append((year, album))
        else:
            inside = _albums_inside_photos_root(path, photos_root)
            if inside:
                year, album_raw = inside
                for year_key, album in lookup.get(_normalize(album_raw), []):
                    if not year or year == year_key:
                        targets.append((year_key, album))
            if not targets:
                names = {_normalize(path.stem)}
                names.update(_normalize(route.get("name", "")) for route in routes)
                candidates = []
                for name in names:
                    candidates.extend(lookup.get(name, []))
                unique = []
                for item in candidates:
                    if item not in unique:
                        unique.append(item)
                if len(unique) == 1:
                    targets = unique
        for year, album in targets:
            existing = album.setdefault("routes", [])
            file_key = path.name
            for route in routes:
                if any(
                    r.get("source") == file_key and r.get("name") == route.get("name")
                    for r in existing
                ):
                    continue
                existing.append(route)
                attached_routes += 1
                route_points = [
                    point for segment in route.get("segments", [])
                    for point in segment.get("points", [])
                ]
                if route_points and album.get("bounds"):
                    lats = [p[0] for p in route_points]
                    lons = [p[1] for p in route_points]
                    bounds = album["bounds"]
                    bounds[0][0] = min(bounds[0][0], min(lats))
                    bounds[0][1] = min(bounds[0][1], min(lons))
                    bounds[1][0] = max(bounds[1][0], max(lats))
                    bounds[1][1] = max(bounds[1][1], max(lons))
                    album["center"] = [
                        round((bounds[0][0] + bounds[1][0]) / 2, 6),
                        round((bounds[0][1] + bounds[1][1]) / 2, 6),
                    ]
                    album["lat"] = album["center"][0]
                    album["lon"] = album["center"][1]
            if existing:
                album.pop("photo_routes", None)
                album.pop("daily_routes", None)
                attached_albums.add((year, album.get("name")))
    return {
        "files": len(seen),
        "routes": attached_routes,
        "albums": len(attached_albums),
    }
