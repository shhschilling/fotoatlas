"""Freeze the observable media list for one reproducible map run."""
from __future__ import annotations

import json
import os
import time
from collections import Counter
from pathlib import Path

from . import cache
from .filters import FilterSet

SF_DATALESS = 0x40000000


def snapshot_fingerprint(files):
    """Fingerprint the observable media list, ignoring timestamps of the scan."""
    core = [
        {
            "path": f.get("path"),
            "size": f.get("size"),
            "mtime_ns": f.get("mtime_ns"),
            "dataless": bool(f.get("dataless")),
        }
        for f in sorted(files, key=lambda x: x.get("path") or "")
    ]
    return cache.digest({"version": 1, "files": core})


def latest_snapshot(library_dir):
    ptr = Path(library_dir) / "data" / "snapshots" / "LATEST.txt"
    if not ptr.exists():
        raise FileNotFoundError(f"no snapshot pointer at {ptr}")
    name = ptr.read_text(encoding="utf-8").strip()
    path = ptr.parent / name
    if not path.exists():
        raise FileNotFoundError(f"snapshot listed in LATEST.txt is missing: {path}")
    return path


def run_snapshot(cfg):
    root = Path(cfg["photos_root"])
    if not root.is_dir():
        raise ValueError(f"photos_root is not a directory: {root}")
    fs = FilterSet(cfg)
    library_dir = Path(cfg["library_dir"])
    files = []
    skipped = 0
    t0 = time.time()
    for dp, dns, fns in os.walk(root):
        rel_dir = os.path.relpath(dp, root).replace(os.sep, "/")
        if rel_dir == ".":
            dns[:] = sorted(
                d for d in dns if not fs.dir_excluded(d, d, top=True)
            )
        else:
            dns[:] = sorted(
                d for d in dns
                if not fs.dir_excluded(rel_dir + "/" + d, d, top=False)
            )
        for name in sorted(fns):
            rel = os.path.relpath(os.path.join(dp, name), root).replace(os.sep, "/")
            if fs.file_excluded(rel, name) or not fs.is_media(rel):
                skipped += 1
                continue
            path = os.path.join(dp, name)
            try:
                st = os.stat(path, follow_symlinks=False)
            except OSError:
                skipped += 1
                continue
            files.append({
                "path": rel,
                "size": st.st_size,
                "mtime_ns": st.st_mtime_ns,
                "blocks": getattr(st, "st_blocks", 0),
                "dataless": bool(getattr(st, "st_flags", 0) & SF_DATALESS),
            })
    fingerprint = snapshot_fingerprint(files)
    out_dir = library_dir / "data" / "snapshots"
    out_dir.mkdir(parents=True, exist_ok=True)
    counts = Counter("dataless" if x["dataless"] else "local" for x in files)
    try:
        previous_path = latest_snapshot(library_dir)
        previous = json.loads(previous_path.read_text(encoding="utf-8"))
        previous_fp = previous.get("fingerprint") or snapshot_fingerprint(
            previous.get("files", [])
        )
    except (OSError, ValueError, FileNotFoundError):
        previous_path = None
        previous_fp = None
    if (
        previous_path is not None
        and previous_fp == fingerprint
        and previous.get("source_root") == str(root)
    ):
        # No media changed: keep the existing frozen snapshot instead of
        # creating a new file on every run.
        summary = {
            "snapshot": str(previous_path),
            "files": len(files),
            "counts": dict(counts),
            "skipped": skipped,
            "seconds": round(time.time() - t0, 1),
            "unchanged": True,
        }
        print(json.dumps(summary, ensure_ascii=False), flush=True)
        return summary

    stamp = time.strftime("%Y%m%d-%H%M%S")
    payload = {
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "source_root": str(root),
        "fingerprint": fingerprint,
        "files": files,
    }
    out = out_dir / (stamp + ".json")
    # Avoid overwriting a snapshot taken within the same second.
    suffix = 1
    while out.exists():
        out = out_dir / f"{stamp}-{suffix}.json"
        suffix += 1
    cache.write_if_changed(
        out, json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    )
    cache.write_if_changed(out_dir / "LATEST.txt", out.name + "\n")
    summary = {
        "snapshot": str(out),
        "files": len(files),
        "counts": dict(counts),
        "skipped": skipped,
        "seconds": round(time.time() - t0, 1),
        "unchanged": False,
    }
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return summary
