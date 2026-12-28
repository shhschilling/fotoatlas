"""Command-line workflow: snapshot -> scan -> previews -> map -> sync."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .approx_gps import run_write_approx_gps
from .config import load_config
from .mapbuild import run_build
from .previews import run_previews
from .scan import run_scan
from .snapshot import run_snapshot
from .sync import run_sync
from .video_proxies import run_video_proxies


def cmd_update(cfg, args):
    run_snapshot(cfg)
    run_scan(cfg)
    run_previews(cfg, workers=args.workers, limit=args.limit)
    run_video_proxies(cfg, workers=min(2, max(1, args.workers)), limit=args.limit)
    run_build(cfg)


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="fotoatlas",
        description="Local-first photo map and safe backup workflow.",
    )
    ap.add_argument("--config", "-c", required=True, help="path to config JSON")
    sub = ap.add_subparsers(dest="command", required=True)

    sub.add_parser("snapshot", help="freeze the current media list")

    p_scan = sub.add_parser("scan", help="extract GPS/date metadata and infer approximate places")
    p_scan.add_argument("--snapshot", help="snapshot JSON (default: latest)")

    p_prev = sub.add_parser("previews", help="create missing browser-friendly image previews")
    p_prev.add_argument("--workers", type=int, default=2)
    p_prev.add_argument("--limit", type=int, default=0)

    p_vid = sub.add_parser("video-proxies", help="create compact browser MP4 previews for videos")
    p_vid.add_argument("--workers", type=int, default=2)
    p_vid.add_argument("--limit", type=int, default=0)
    p_vid.add_argument("--force", action="store_true", help="regenerate existing proxies (e.g. after switching to compact profile)")

    sub.add_parser("build", help="build local map pages")

    p_update = sub.add_parser("update", help="snapshot + scan + previews + video proxies + build")
    p_update.add_argument("--workers", type=int, default=2)
    p_update.add_argument("--limit", type=int, default=0)

    p_gps = sub.add_parser("write-approx-gps", help="optionally write marked approximate GPS into photos")
    p_gps.add_argument("--apply", action="store_true")
    p_gps.add_argument("--limit", type=int, default=0)
    p_gps.add_argument("--prefix", default="")

    p_sync = sub.add_parser("sync", help="plan or apply a safe backup sync")
    p_sync.add_argument("--apply", metavar="PLAN.json", help="apply a previously generated plan")
    p_sync.add_argument("--dry-run", action="store_true", help="default: only write a plan")

    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    if args.command == "snapshot":
        run_snapshot(cfg)
    elif args.command == "scan":
        run_scan(cfg, snapshot=args.snapshot)
    elif args.command == "previews":
        run_previews(cfg, workers=args.workers, limit=args.limit)
    elif args.command == "video-proxies":
        run_video_proxies(cfg, workers=args.workers, limit=args.limit, force=args.force)
    elif args.command == "build":
        run_build(cfg)
    elif args.command == "update":
        cmd_update(cfg, args)
    elif args.command == "write-approx-gps":
        result = run_write_approx_gps(
            cfg, apply=args.apply, limit=args.limit, prefix=args.prefix
        )
        print(json.dumps(result, ensure_ascii=False), flush=True)
    elif args.command == "sync":
        run_sync(cfg, apply_plan_path=args.apply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
