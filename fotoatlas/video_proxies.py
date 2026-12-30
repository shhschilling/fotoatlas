"""Create compact browser-playable H.264/AAC MP4 previews for videos.

Uses ffmpeg when available (Windows, macOS, Linux). On macOS it can fall back
to avconvert and VLC; VLC is also supported on Windows when installed.
Proxies are deliberately small (low resolution / low bitrate) so they play in
every browser and can be kept local; online-only source files are never opened.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import cache

SF_DATALESS = 0x40000000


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
    rel, year, outroot, source, force = task
    out = Path(outroot) / proxy_rel(year, rel)
    out.parent.mkdir(parents=True, exist_ok=True)
    if not force:
        existing = cache.existing_artifact(out)
        if existing is not None:
            try:
                ost = existing.stat()
                if ost.st_size > 1000 and not (getattr(ost, "st_flags", 0) & SF_DATALESS):
                    return "skipped", rel, 0, None
            except OSError:
                pass
    tmp = out.with_name(f"{out.stem}.{os.getpid()}.tmp.mp4")
    try:
        messages = []
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            try:
                proc = subprocess.run(
                    [
                        ffmpeg, "-y", "-loglevel", "error", "-i", str(source),
                        "-vf", "scale=640:360:force_original_aspect_ratio=decrease:force_divisible_by=2",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "30",
                        "-maxrate", "350k", "-bufsize", "700k",
                        "-c:a", "aac", "-b:a", "48k", "-ac", "1",
                        "-movflags", "+faststart",
                        str(tmp),
                    ],
                    capture_output=True, text=True, timeout=1800,
                )
                if proc.returncode == 0 and tmp.exists() and tmp.stat().st_size > 1000:
                    os.replace(tmp, out)
                    return "written-ffmpeg", rel, out.stat().st_size, None
                messages.append(
                    "ffmpeg: " + (proc.stderr or proc.stdout or "failed").strip().replace("\n", " ")[-160:]
                )
            except Exception as exc:
                messages.append(f"ffmpeg {type(exc).__name__}: {str(exc)[:100]}")
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
        if os.path.isfile("/usr/bin/avconvert"):
            proc = subprocess.run(
                [
                    "/usr/bin/avconvert", "--source", str(source),
                    "--preset", "PresetLowQuality", "--output", str(tmp), "--replace",
                ],
                capture_output=True, text=True, timeout=1800,
            )
            if proc.returncode == 0 and tmp.exists() and tmp.stat().st_size > 1000:
                os.replace(tmp, out)
                return "written-avconvert", rel, out.stat().st_size, None
            messages.append(
                "avconvert: " + (proc.stderr or proc.stdout or "failed").strip().replace("\n", " ")[-160:]
            )
        vlc_candidates = [
            Path("/Applications/VLC.app/Contents/MacOS/VLC"),
            Path(r"C:\Program Files\VideoLAN\VLC\vlc.exe"),
            Path(r"C:\Program Files (x86)\VideoLAN\VLC\vlc.exe"),
        ]
        vlc = next((candidate for candidate in vlc_candidates if candidate.is_file()), None)
        if vlc:
            if tmp.exists():
                tmp.unlink()
            route = (
                "#transcode{vcodec=h264,vb=250,scale=0.5,acodec=mp4a,ab=48,"
                "channels=1,samplerate=44100}:std{access=file,mux=mp4,dst="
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
                messages.append(
                    "VLC: " + (vproc.stderr or vproc.stdout or "failed").strip().replace("\n", " ")[-100:]
                )
            except Exception as exc:
                messages.append(f"VLC {type(exc).__name__}: {str(exc)[:100]}")
        return "failed", rel, 0, " | ".join(messages)[:300] or "No video converter found (install ffmpeg)"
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
    cache.write_if_changed(
        lib / "data" / "video_proxy_summary.json",
        json.dumps(summary, ensure_ascii=False, indent=2),
    )
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return summary
