"""Content fingerprints, conditional writes and sync-conflict tolerant paths.

The pipeline must be idempotent: running it twice without changing photos,
configuration or assets should not create new snapshots or rewrite generated
pages.  Fingerprints therefore cover only meaningful content, never volatile
timestamps such as a build's ``generated`` field.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

# OneDrive (and some other sync clients) rename a colliding local file to
# ``name.ext (YYYY-MM-DD HH:MM:SS +0000)``.  The canonical name then looks
# missing even though a valid copy exists.
_CONFLICT_RE = re.compile(
    r"^(?P<base>.+\.(?:jpg|jpeg|png|webp|mp4|mov|m4v)) "
    r"\(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} [+-]\d{4}\)$"
)


def canonical_json(value) -> str:
    """Stable JSON representation used for content fingerprints."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value) -> str:
    """SHA-256 fingerprint of any JSON-serialisable value."""
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def file_digest(path) -> str:
    """SHA-256 of a file's bytes (returned as empty string if unreadable)."""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
    except OSError:
        return ""
    return h.hexdigest()


def write_if_changed(path, data) -> bool:
    """Write ``data`` only when the file is missing or its bytes differ.

    ``data`` may be str or bytes.  Returns True when the file was written.
    Existing files keep their mtime, avoiding needless sync uploads and
    browser cache invalidation.
    """
    path = Path(path)
    payload = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    try:
        if path.is_file() and path.stat().st_size == len(payload):
            if path.read_bytes() == payload:
                return False
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        with open(tmp, "wb") as fh:
            fh.write(payload)
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    return True


def write_json_if_changed(path, value, **dump_kwargs) -> bool:
    """Write JSON only if it changed; returns True when written."""
    return write_if_changed(
        path, json.dumps(value, ensure_ascii=False, **dump_kwargs)
    )


def existing_artifact(path):
    """Return the canonical derived file, or a sync-conflict copy of it."""
    path = Path(path)
    try:
        if path.is_file() and path.stat().st_size > 0:
            return path
    except OSError:
        pass
    best = None
    try:
        siblings = list(path.parent.iterdir())
    except OSError:
        return None
    for candidate in siblings:
        m = _CONFLICT_RE.match(candidate.name)
        if not m or m.group("base") != path.name:
            continue
        try:
            st = candidate.stat()
        except OSError:
            continue
        if st.st_size > 0 and (best is None or st.st_mtime_ns > best[0]):
            best = (st.st_mtime_ns, candidate)
    return best[1] if best else None


def is_conflict_copy_name(name: str, canonical_name: str) -> bool:
    """True when ``name`` is a sync-conflict copy of ``canonical_name``."""
    m = _CONFLICT_RE.match(name)
    return bool(m and m.group("base") == canonical_name)


def conflict_canonical_name(name: str):
    """Return the canonical name for a sync-conflict copy, else None."""
    m = _CONFLICT_RE.match(name)
    return m.group("base") if m else None
