"""Create browser-playable MP4 proxies for legacy video formats on macOS."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

SF_DATALESS = 0x40000000
DIRECT_BROWSER_EXTS = {".mp4", ".m4v", ".mov", ".webm"}


def proxy_rel(year, rel_path):
    digest = hashlib.sha1(rel_path.encode("utf-8")).hexdigest()[:16]
    return f"video_previews/{year}/{digest}.mp4"


def find_readable_source(root, rel, fallback_roots):
    candidates = [Path(root) / rel]
    candidates += [Path(base) / rel for base in fallback_roots]
    for candidate in candidates:
        try:
            st = candidate.stat()
        except OSError:
            continue
        if st.st_size > 0 and not (getattr(st, "st_flags", 0) & SF_DATALESS):
            return candidate
    return None


def convert(task):
    rel, year, outroot, source = task
    out = Path(outroot) / proxy_rel(year, rel)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and out.stat().st_size > 1000:
        return "skipped", rel, 0, None
    tmp = out.with_name(f"{out.stem}.{os.getpid()}.tmp.mp4")
    try:
        proc = subprocess.run(
            [
                "/usr/bin/avconvert", "--source", str(source),
                "--preset", "Preset960x540", "--output", str(tmp), "--replace",
            ],
            capture_output=True, text=True, timeout=1800,
        )
        if proc.returncode != 0 or not tmp.exists() or tmp.stat().st_size <= 1000:
            message = (proc.stderr or proc.stdout or "avconvert failed").strip().replace("\n", " ")
            vlc = Path("/Applications/VLC.app/Contents/MacOS/VLC")
            if vlc.is_file():
                if tmp.exists():
                    tmp.unlink()
                route = (
                    "#transcode{vcodec=h264,vb=1200,acodec=mp4a,ab=128,"
                    "channels=2,samplerate=44100}:std{access=file,mux=mp4,dst="
                    + str(tmp) + "}"
                )
                try:
                    vproc = subprocess.run(
                        [
                            str(vlc), "-I", "dummy", "--play-and-exit",
                            "--sout", route, str(source), "vlc://quit",
                        ],
                        capture_output=True, text=True, timeout=1800,
                    )
                    if vproc.returncode == 0 and tmp.exists() and tmp.stat().st_size > 1000:
                        os.replace(tmp, out)
                        return "written-vlc", rel, out.stat().st_size, None
                    message += " | VLC: " + (vproc.stderr or vproc.stdout or "failed").strip().replace("\n", " ")[-100:]
                except Exception as exc:
                    message += f" | VLC {type(exc).__name__}: {str(exc)[:100]}"
            return "failed", rel, 0, message[:220]
        os.replace(tmp, out)
        return "written", rel, out.stat().st_size, None
    except Exception as exc:
        return "failed", rel, 0, f"{type(exc).__name__}: {str(exc)[:180]}"
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def run_video_proxies(cfg, workers=2, limit=0):
    lib = Path(cfg["library_dir"])
    raw = json.loads((lib / "data" / "photo_points.json").read_text(encoding="utf-8"))
    root = raw["source_root"]
    fallback_roots = cfg["video"].get("fallback_roots") or []
    tasks = []
    missing = []
    for p in raw.get("points", []) + raw.get("approx_points", []):
        if p.get("kind") != "video" or not p.get("path"):
            continue
        rel = p["path"]
        ext = os.path.splitext(rel)[1].lower()
        if ext in DIRECT_BROWSER_EXTS:
            continue
        source = find_readable_source(root, rel, fallback_roots)
        if source is None:
            missing.append(rel)
            continue
        tasks.append((rel, p.get("year"), str(lib), source))
    if limit:
        tasks = tasks[:limit]
    counts = {}
    failures = []
    total_bytes = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = [pool.submit(convert, task) for task in tasks]
        for i, future in enumerate(as_completed(futures), 1):
            status, rel, nbytes, err = future.result()
            counts[status] = counts.get(status, 0) + 1
            total_bytes += nbytes
            if err:
                failures.append({"path": rel, "error": err})
            if i % 25 == 0 or i == len(tasks):
                print(f"video proxies {i}/{len(tasks)} {time.time()-t0:.1f}s {counts}", flush=True)
    summary = {
        "videos": len(tasks),
        "missing_or_online_only": len(missing),
        "counts": counts,
        "bytes": total_bytes,
        "seconds": round(time.time() - t0, 1),
        "failures": failures[:30],
    }
    (lib / "data").mkdir(parents=True, exist_ok=True)
    (lib / "data" / "video_proxy_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return summary
