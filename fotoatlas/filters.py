"""Configurable, privacy-friendly file filters (no personal names in code)."""
from __future__ import annotations

import fnmatch
import os
import re
from pathlib import Path

SCREENSHOT_RE = re.compile(
    r"screenshot|screen[\s_-]?shot|screen[\s_-]?capture|screencapture|"
    r"bildschirmfoto|bildschirmaufnahme|capture[\s_-]?d[’']?[ée]cran|"
    r"captura de pantalla|skärmavbild|schermafbeelding",
    re.I,
)


def glob_match(rel, pattern):
    rel = rel.replace("\\", "/")
    pattern = pattern.replace("\\", "/")
    if fnmatch.fnmatchcase(rel, pattern):
        return True
    if pattern.endswith("/**") and fnmatch.fnmatchcase(rel, pattern[:-3]):
        return True
    return False


def matches_any(rel, patterns):
    return any(glob_match(rel, p) for p in patterns if p)


def _relative_inside(child, parent):
    try:
        child = Path(child).resolve()
        parent = Path(parent).resolve()
        return child.relative_to(parent).as_posix()
    except (ValueError, OSError):
        return ""


class FilterSet:
    def __init__(self, cfg, for_sync=False):
        self.cfg = cfg
        self.photos_root = Path(cfg["photos_root"])
        self.library_dir = Path(cfg["library_dir"])
        self.library_rel = _relative_inside(self.library_dir, self.photos_root)
        if self.library_rel == ".":
            self.library_rel = ""
        if for_sync:
            self.top_patterns = ["*"]
            self.exclude_globs = list(cfg["filters"].get("exclude_globs") or [])
            self.exclude_globs += list(cfg["backup"].get("exclude_globs") or [])
            self.exclude_dir_names = list(cfg["backup"].get("exclude_dir_names") or [])
            self.skip_screenshots = False
            self.include_exts = None
        else:
            self.top_patterns = list(
                cfg["filters"].get("top_level_allow_globs") or ["*"]
            )
            self.exclude_globs = list(cfg["filters"].get("exclude_globs") or [])
            self.exclude_dir_names = list(
                cfg["filters"].get("exclude_dir_names") or []
            )
            self.skip_screenshots = bool(
                cfg["filters"].get("skip_screenshots", True)
            )
            self.include_exts = set(
                cfg["filters"].get("include_extensions") or []
            )

    def _inside_library(self, rel):
        if not self.library_rel:
            return False
        return rel == self.library_rel or rel.startswith(self.library_rel + "/")

    def _name_excluded(self, name):
        if name.startswith("."):
            return True
        low = name.casefold()
        return any(
            fnmatch.fnmatchcase(low, pat.casefold())
            for pat in self.exclude_dir_names
        )

    def top_allowed(self, name):
        return any(
            fnmatch.fnmatchcase(name, pat) for pat in self.top_patterns
        )

    def dir_excluded(self, rel_dir, name, top=False):
        if self._name_excluded(name) or self._inside_library(rel_dir):
            return True
        if top and not self.top_allowed(name):
            return True
        return matches_any(rel_dir, self.exclude_globs)

    def file_excluded(self, rel, name):
        if name.startswith(".") or self._inside_library(rel):
            return True
        if matches_any(rel, self.exclude_globs):
            return True
        if self.skip_screenshots and SCREENSHOT_RE.search(rel):
            return True
        return False

    def is_media(self, rel):
        ext = os.path.splitext(rel)[1].lower()
        return ext in self.include_exts and ext != ".pdf"
