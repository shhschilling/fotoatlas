"""Conservative, configurable approximate locations for photos without GPS.

No network calls and no hidden personal name lists. Ignored names and manual
place aliases come from the user's configuration.
"""
from __future__ import annotations

import math
import os
import re
import statistics
import unicodedata
from datetime import datetime

from .geocode import Geocoder

GENERIC_COMPONENTS = {
    "fotos", "foto", "photos", "photo", "bilder", "bild", "pictures",
    "picture", "pics", "pic", "camera roll", "cameraroll", "kamera",
    "camera", "upload", "uploads", "unsorted", "save", "saved", "preview",
    "previews", "thumbs", "thumbnails", "thumb", "icon", "html", "original",
    "originale", "bearbeitet", "edited", "export", "exports", "kopie",
    "kopien", "copy", "backup", "filme", "movies", "videos", "video",
    "reise", "trip", "urlaub", "ferien", "dropbox", "whatsapp", "signal",
    "telegram", "screenshots", "screenshot", "scans", "scan", "dokumente",
    "dokument", "sortiert", "unsortiert", "unbekannt", "diverses",
    "sonstiges", "auswahl", "best of", "selection", "selektion", "album",
    "images", "image", "media", "dateien", "files", "dcim",
}

DATE_PREFIX_RE = re.compile(
    r"^\d{4}[-_.]?(?:\d{2}[-_.]?(?:\d{2})?)?[\s_-]*"
)
DATE_SEQ_RE = re.compile(r"^\d{1,2}[.\-/]\d{1,2}(?:[.\-/]\d{2,4})?[\s_-]*")


def fold(value):
    text = str(value or "").lower().replace("ß", "ss")
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue")):
        text = text.replace(a, b)
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", text.replace("_", " ").replace("-", " ")).strip()


def compact(value):
    return re.sub(r"[^a-z0-9]", "", fold(value))


def place_label(component):
    raw = str(component or "").strip()
    raw = DATE_PREFIX_RE.sub("", raw)
    raw = DATE_SEQ_RE.sub("", raw)
    raw = raw.replace("_", " ").replace("%20", " ").strip(" -_.,")
    return raw or str(component or "").strip()


def key_for_component(component, ignore_names=()):
    label = place_label(component)
    folded = fold(label)
    key = compact(label)
    ignored = {compact(x) for x in ignore_names if compact(x)}
    if not key or key in ignored or len(key) < 3 or folded in GENERIC_COMPONENTS:
        return ""
    if not re.search(r"[a-z]", folded):
        return ""
    if re.fullmatch(r"(?:19|20)\d{2}", folded):
        return ""
    return key


def haversine_km(lat1, lon1, lat2, lon2):
    radius = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(a)))


def _stats(anchors):
    if not anchors:
        return None
    lat = statistics.median(a[0] for a in anchors)
    lon = statistics.median(a[1] for a in anchors)
    if max(a[1] for a in anchors) - min(a[1] for a in anchors) > 180:
        shifted = [(a[0], a[1] + 360 if a[1] < 0 else a[1]) for a in anchors]
        lon = statistics.median(a[1] for a in shifted)
        if lon > 180:
            lon -= 360
    radius = max(haversine_km(lat, lon, a[0], a[1]) for a in anchors)
    return lat, lon, radius


def _manual_match(path, manual):
    path_key = compact(path)
    for label, spec in (manual or {}).items():
        if not isinstance(spec, dict):
            continue
        path_glob = spec.get("path_glob")
        if path_glob:
            import fnmatch
            if not fnmatch.fnmatchcase(path, path_glob):
                continue
        aliases = spec.get("aliases") or [label]
        for alias in aliases:
            alias_key = compact(alias)
            if alias_key and alias_key in path_key:
                return label, spec
    return None, None


def _album_key(dirs):
    if not dirs:
        return ""
    if len(dirs) >= 2 and len(dirs[0]) == 4 and dirs[0].isdigit():
        return dirs[0] + "/" + dirs[1]
    return dirs[0]


def infer_approximate(gps_points, unlocated, cfg):
    """Return (approx_points, unresolved, stats).

    gps_points must contain real, measured GPS only. unlocated are records
    with a path/year/date but no usable coordinates.
    """
    places = cfg.get("places", {})
    ignore_names = places.get("ignore_names") or []
    manual = places.get("manual") or {}
    max_radius = float(places.get("max_anchor_radius_km", 100))
    allow_name_anchors = bool(places.get("allow_folder_name_anchors", True))

    geocoder = Geocoder(places, GENERIC_COMPONENTS)
    dir_anchors = {}
    date_dir_anchors = {}
    date_album_anchors = {}
    album_days = {}
    name_anchors = {}
    for p in gps_points:
        try:
            lat, lon = float(p["lat"]), float(p["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        path = p.get("path") or ""
        dirs = path.split("/")[:-1]
        dir_key = "/".join(dirs)
        if dirs:
            dir_anchors.setdefault(dir_key, []).append((lat, lon))
            day = (p.get("date") or "")[:10]
            if day:
                date_dir_anchors.setdefault((dir_key, day), []).append((lat, lon))
                album_key = _album_key(dirs)
                if album_key:
                    date_album_anchors.setdefault((album_key, day), []).append((lat, lon))
                    album_days.setdefault(album_key, set()).add(day)
        for component in set(dirs):
            key = key_for_component(component, ignore_names)
            if key:
                name_anchors.setdefault(key, []).append((lat, lon, component))

    approx = []
    unresolved = []
    stats = {"manual": 0, "same-date": 0, "same-album-date": 0, "nearest-album-date": 0, "folder-anchor": 0, "name-anchor": 0}
    for item in unlocated:
        path = item.get("path") or ""
        dirs = path.split("/")[:-1]
        found = None
        manual_label, spec = _manual_match(path, manual)
        if spec and spec.get("lat") is not None and spec.get("lon") is not None:
            try:
                lat = float(spec["lat"])
                lon = float(spec["lon"])
                if -90 <= lat <= 90 and -180 <= lon <= 180:
                    found = {
                        "lat": lat, "lon": lon,
                        "radius": float(spec.get("radius_km", 25)),
                        "anchors": [],
                        "method": "manual-place",
                        "label": spec.get("label") or manual_label,
                        "confidence": spec.get("confidence", "medium"),
                    }
            except (TypeError, ValueError):
                pass
        if found is None and dirs:
            day = (item.get("date") or "")[:10]
            anchors = date_dir_anchors.get(("/".join(dirs), day)) if day else None
            if anchors:
                st = _stats(anchors)
                if st and st[2] <= max_radius:
                    label_component = next(
                        (d for d in reversed(dirs) if key_for_component(d, ignore_names)),
                        dirs[-1],
                    )
                    found = {
                        "lat": st[0], "lon": st[1], "radius": st[2],
                        "anchors": anchors, "method": "same-date",
                        "label": manual_label or place_label(label_component),
                        "confidence": "medium" if len(anchors) >= 2 and st[2] <= 25 else "low",
                    }
        if found is None and dirs:
            day = (item.get("date") or "")[:10]
            album_key = _album_key(dirs)
            anchors = date_album_anchors.get((album_key, day)) if day and album_key else None
            if anchors:
                st = _stats(anchors)
                if st and st[2] <= max_radius:
                    label_dir = dirs[1] if len(dirs) >= 2 and len(dirs[0]) == 4 and dirs[0].isdigit() else dirs[-1]
                    found = {
                        "lat": st[0], "lon": st[1], "radius": st[2],
                        "anchors": anchors, "method": "same-album-date",
                        "label": manual_label or place_label(label_dir),
                        "confidence": "medium" if len(anchors) >= 2 and st[2] <= 25 else "low",
                    }
        if found is None and dirs:
            try:
                wanted = datetime.strptime(day, "%Y-%m-%d").date()
                nearest = None
                for other_day in sorted(album_days.get(album_key, set())):
                    delta = abs((datetime.strptime(other_day, "%Y-%m-%d").date() - wanted).days)
                    if 0 < delta <= 2 and (nearest is None or delta < nearest[0]):
                        nearest = (delta, other_day)
                if nearest is not None:
                    anchors = date_album_anchors.get((album_key, nearest[1]))
                    st = _stats(anchors) if anchors else None
                    if st and st[2] <= max_radius:
                        label_dir = dirs[1] if len(dirs) >= 2 and len(dirs[0]) == 4 and dirs[0].isdigit() else dirs[-1]
                        found = {
                            "lat": st[0], "lon": st[1], "radius": st[2],
                            "anchors": anchors, "method": "nearest-album-date",
                            "label": manual_label or place_label(label_dir),
                            "confidence": "low",
                        }
            except (ValueError, TypeError):
                pass
        if found is None and dirs:
            for i in range(len(dirs) - 1, -1, -1):
                if not key_for_component(dirs[i], ignore_names):
                    continue
                anchors = dir_anchors.get("/".join(dirs[:i + 1]))
                if not anchors:
                    continue
                st = _stats(anchors)
                if st and st[2] <= max_radius:
                    found = {
                        "lat": st[0], "lon": st[1], "radius": st[2],
                        "anchors": anchors, "method": "folder-anchor",
                        "label": manual_label or place_label(dirs[i]),
                        "confidence": "medium" if len(anchors) >= 2 and st[2] <= 25 else "low",
                    }
                break
        if found is None and allow_name_anchors and dirs:
            for i in range(len(dirs) - 1, -1, -1):
                key = key_for_component(dirs[i], ignore_names)
                if not key:
                    continue
                anchors = name_anchors.get(key)
                if not anchors:
                    continue
                st = _stats([(a[0], a[1]) for a in anchors])
                if st and st[2] <= max_radius:
                    found = {
                        "lat": st[0], "lon": st[1], "radius": st[2],
                        "anchors": [(a[0], a[1]) for a in anchors],
                        "method": "name-anchor",
                        "label": manual_label or place_label(dirs[i]),
                        "confidence": "low",
                    }
                break
        if found is None and geocoder.enabled:
            for component in reversed(dirs):
                point = geocoder.lookup(component)
                if point:
                    found = {
                        "lat": point["lat"], "lon": point["lon"], "radius": 15,
                        "anchors": [], "method": "folder-geocode",
                        "label": point["name"], "confidence": "low",
                    }
                    break
        if found is None:
            if manual_label:
                item = dict(item)
                item["manual_place_without_coordinates"] = manual_label
            unresolved.append(item)
            continue
        rec = dict(item)
        rec.update({
            "lat": round(float(found["lat"]), 6),
            "lon": round(float(found["lon"]), 6),
            "approx": True,
            "method": found["method"],
            "location_source": found["method"],
            "location_label": found["label"],
            "location_confidence": found["confidence"],
            "anchor_count": len(found["anchors"]),
            "radius_km": round(float(found["radius"]), 1),
        })
        approx.append(rec)
        stats[found["method"]] = stats.get(found["method"], 0) + 1
    return approx, unresolved, stats
