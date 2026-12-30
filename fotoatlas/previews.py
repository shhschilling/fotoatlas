"""Create metadata-free, browser-friendly JPEG previews for located images."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import cache

try:
    from PIL import Image, ImageOps
except Exception:
    Image = None
    ImageOps = None

SF_DATALESS = 0x40000000


def preview_rel(year, rel_path):
    digest = hashlib.sha1(rel_path.encode("utf-8")).hexdigest()[:16]
    return f"previews/{year}/{digest}.jpg"


def _readable(path):
    try:
        st = os.stat(path, follow_symlinks=False)
    except OSError:
        return False
    return st.st_size > 0 and not (getattr(st, "st_flags", 0) & SF_DATALESS)


def _find_source(root, rel, fallback_roots):
    candidate = Path(root) / rel
    if _readable(candidate):
        return candidate
    for base in fallback_roots:
        candidate = Path(base) / rel
        if _readable(candidate):
            return candidate
    return None


def _save_pillow(source, dest, max_side, quality):
    with Image.open(source) as im:
        try:
            im.draft("RGB", (max_side, max_side))
        except Exception:
            pass
        try:
            im = ImageOps.exif_transpose(im)
        except Exception:
            pass
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            background = Image.new("RGB", rgba.size, (255, 255, 255))
            background.paste(rgba, mask=rgba.getchannel("A"))
            im = background
        if im.mode != "RGB":
            im = im.convert("RGB")
        im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        tmp = dest.with_name(dest.stem + f".{os.getpid()}.tmp.jpg")
        try:
            im.save(tmp, "JPEG", quality=quality, optimize=True, progressive=True)
            os.replace(tmp, dest)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass


def _save_sips(source, dest, max_side, quality):
    tmp = dest.with_name(dest.stem + f".{os.getpid()}.sips.jpg")
    try:
        proc = subprocess.run(
            [
                "/usr/bin/sips", "-Z", str(max_side), "-s", "format", "jpeg",
                "-s", "formatOptions", str(quality), str(source), "--out", str(tmp),
            ],
            capture_output=True, text=True, timeout=60,
        )
        if proc.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 100:
            raise RuntimeError((proc.stderr or proc.stdout or "sips failed").strip()[:160])
        os.replace(tmp, dest)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def make_one(task):
    source_text, dest_text, max_side, quality = task
    source = Path(source_text)
    dest = Path(dest_text)
    dest.parent.mkdir(parents=True, exist_ok=True)
    existing = cache.existing_artifact(dest)
    if existing is not None and existing.stat().st_size > 500:
        return "skipped", existing.stat().st_size, None
    errors = []
    if Image is not None:
        try:
            _save_pillow(source, dest, max_side, quality)
            return "written", dest.stat().st_size, None
        except Exception as exc:
            errors.append(f"Pillow {type(exc).__name__}: {str(exc)[:100]}")
    if os.path.isfile("/usr/bin/sips"):
        try:
            _save_sips(source, dest, max_side, quality)
            return "written-sips", dest.stat().st_size, None
        except Exception as exc:
            errors.append(f"sips {type(exc).__name__}: {str(exc)[:100]}")
    return "failed", 0, " | ".join(errors) or "Pillow not installed and sips unavailable"


def run_previews(cfg, workers=2, limit=0):
    lib = Path(cfg["library_dir"])
    raw = json.loads((lib / "data" / "photo_points.json").read_text(encoding="utf-8"))
    root = raw["source_root"]
    fallback_roots = cfg["previews"].get("fallback_roots") or []
    max_side = int(cfg["previews"].get("max_side", 1200))
    quality = int(cfg["previews"].get("quality", 78))
    tasks = []
    missing = []
    for p in raw.get("points", []) + raw.get("approx_points", []):
        if p.get("kind") != "image" or not p.get("path"):
            continue
        rel = p["path"]
        if rel.lower().endswith(".pdf"):
            continue
        source = _find_source(root, rel, fallback_roots)
        if source is None:
            missing.append(rel)
            continue
        tasks.append((
            str(source),
            str(lib / preview_rel(p.get("year") or "unknown", rel)),
            max_side, quality,
        ))
    if limit:
        tasks = tasks[:limit]
    counts = {}
    failures = []
    total_bytes = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for i, (status, nbytes, err) in enumerate(pool.map(make_one, tasks), 1):
            counts[status] = counts.get(status, 0) + 1
            total_bytes += nbytes
            if err:
                failures.append(err)
            if i % 100 == 0 or i == len(tasks):
                print(f"previews {i}/{len(tasks)} {time.time()-t0:.1f}s {counts}", flush=True)
    summary = {
        "images": len(tasks),
        "missing_or_online_only": len(missing),
        "counts": counts,
        "bytes": total_bytes,
        "seconds": round(time.time() - t0, 1),
        "failures": failures[:30],
    }
    (lib / "data").mkdir(parents=True, exist_ok=True)
    cache.write_if_changed(
        lib / "data" / "preview_summary.json",
        json.dumps(summary, ensure_ascii=False, indent=2),
    )
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return summary
