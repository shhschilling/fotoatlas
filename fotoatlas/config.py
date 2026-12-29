"""Configuration loading and defaults for Photo Atlas."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

DEFAULT_EXTENSIONS = [
    ".rw2", ".jpg", ".jpeg", ".jpe", ".jfif", ".heic", ".heif", ".dng",
    ".png", ".tif", ".tiff", ".nef", ".gif", ".webp", ".bmp", ".cr2",
    ".cr3", ".arw", ".orf", ".raf", ".pef", ".srw", ".mpo",
    ".mp4", ".mov", ".m4v", ".3gp", ".3g2", ".mts", ".avi", ".mkv",
    ".webm", ".wmv", ".flv", ".mpg", ".mpeg", ".ts",
]

DEFAULT_EXCLUDED_DIR_NAMES = [
    "@eaDir", "#recycle", "#snapshot", "lost+found",
    "System Volume Information", "$RECYCLE.BIN",
]

DEFAULTS = {
    "title": "My Photo Atlas",
    "photos_root": "",
    "library_dir": "",
    "filters": {
        "top_level_allow_globs": ["*"],
        "exclude_globs": [],
        "exclude_dir_names": [],
        "include_extensions": [],
        "skip_screenshots": True,
    },
    "places": {
        "ignore_names": [],
        "manual": {},
        "geocode": {"enabled": False},
        "max_anchor_radius_km": 100,
        "allow_folder_name_anchors": True,
    },
    "previews": {
        "max_side": 1200,
        "quality": 78,
        "fallback_roots": [],
    },
    "video": {
        "fallback_roots": [],
    },
    "map": {
        "helper_url": "",
        "show_approx_labels": True,
    },
    "gpx": {
        "enabled": True,
        "roots": [],
        "mappings": [],
        "max_gap_hours": 6,
    },
    "backup": {
        "target_root": "",
        "mirror_globs": [],
        "exclude_globs": [],
        "exclude_dir_names": [],
        "archive_conflicts": True,
        "archive_dir": "_smartsync_conflicts",
    },
    "approximate_gps": {
        "marker": "APPROXIMATE - Photo Atlas folder/date inference",
        "area": "Approximate location; not measured GPS",
    },
}


def _deep_merge(base, override):
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _resolve(base_dir, value):
    if not value:
        return ""
    path = Path(os.path.expanduser(str(value)))
    if not path.is_absolute():
        path = base_dir / path
    return str(path.resolve())


def load_config(path):
    """Load a JSON config, resolve paths relative to the config file."""
    path = Path(path).expanduser().resolve()
    raw = json.loads(path.read_text(encoding="utf-8"))
    return resolve_config(path, raw)


def resolve_config(path, raw):
    """Apply defaults to a settings dictionary without modifying it."""
    cfg = _deep_merge(DEFAULTS, raw)
    base = path.parent
    cfg["_config_path"] = str(path)
    cfg["_config_dir"] = str(base)
    cfg["photos_root"] = _resolve(base, cfg.get("photos_root"))
    if not cfg["photos_root"]:
        raise ValueError("config: photos_root is required")
    if not cfg.get("library_dir"):
        cfg["library_dir"] = str(Path(cfg["photos_root"]) / ".fotoatlas")
    else:
        cfg["library_dir"] = _resolve(base, cfg["library_dir"])
    cfg["previews"]["fallback_roots"] = [
        _resolve(base, x) for x in cfg["previews"].get("fallback_roots", [])
    ]
    cfg["video"]["fallback_roots"] = [
        _resolve(base, x) for x in cfg["video"].get("fallback_roots", [])
    ]
    cfg["gpx"]["roots"] = [
        _resolve(base, x) for x in cfg["gpx"].get("roots", [])
    ]
    for mapping in cfg["gpx"].get("mappings", []):
        if isinstance(mapping, dict) and mapping.get("file"):
            mapping["file"] = _resolve(base, mapping["file"])
    cfg["backup"]["target_root"] = _resolve(base, cfg["backup"].get("target_root", ""))
    exts = cfg["filters"].get("include_extensions") or DEFAULT_EXTENSIONS
    cfg["filters"]["include_extensions"] = sorted({str(x).lower() for x in exts})
    cfg["filters"]["exclude_dir_names"] = list(
        dict.fromkeys(DEFAULT_EXCLUDED_DIR_NAMES + list(cfg["filters"].get("exclude_dir_names") or []))
    )
    cfg["backup"]["exclude_dir_names"] = list(
        dict.fromkeys(
            DEFAULT_EXCLUDED_DIR_NAMES
            + list(cfg["filters"].get("exclude_dir_names") or [])
            + list(cfg["backup"].get("exclude_dir_names") or [])
        )
    )
    return cfg
