"""Shared command-line options for update.sh and update.ps1."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from fotoatlas.config import resolve_config
from fotoatlas.workflow import cmd_update, run_sync

DEFAULT_CONFIG = Path(__file__).resolve().with_name("config.json")


def parser():
    ap = argparse.ArgumentParser(
        prog="./update.sh" if os.name != "nt" else "python update.py",
        description="Build an offline photo atlas. Open index.html in the output folder.",
        epilog='First run: %(prog)s --photos "Photos" --output "My Atlas" --save',
        allow_abbrev=False,
    )
    ap.add_argument("--photos", metavar="DIR", help="folder containing your photos")
    ap.add_argument("--output", metavar="DIR", help="folder for index.html and previews")
    ap.add_argument("--title", help="name displayed in the atlas")
    geo = ap.add_mutually_exclusive_group()
    geo.add_argument("--geocode", dest="geocode", action="store_true",
                     help="use offline folder-name lookup for photos missing GPS")
    geo.add_argument("--no-geocode", dest="geocode", action="store_false",
                     help="disable folder-name lookup for this run")
    ap.set_defaults(geocode=None, limit=0)
    ap.add_argument("--save", action="store_true", help="remember these settings for later runs")
    ap.add_argument("--config", "-c", help="settings file (default: config.json beside the scripts)")
    ap.add_argument("--workers", "-w", type=int, default=2, help="preview workers (default: 2)")
    ap.add_argument("--backup-dir", metavar="DIR", help="backup destination, separate from the atlas")
    ap.add_argument("--backup", action="store_true", help="also create a backup plan (dry run)")
    ap.add_argument("--apply-plan", metavar="FILE", help="apply an existing backup plan to its recorded destination")
    return ap


def settings(args):
    path = Path(args.config or os.environ.get("FOTOATLAS_CONFIG") or DEFAULT_CONFIG).expanduser().resolve()
    if path.exists():
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"Expected a JSON object in {path}")
    elif args.config and not args.save:
        raise ValueError(f"Settings file not found: {path}. Use --save to create it.")
    else:
        raw = {}

    # CLI paths start at the caller's folder. Saved relative paths still use the config folder.
    if args.photos:
        raw["photos_root"] = str(Path(args.photos).expanduser().resolve())
    if not raw.get("photos_root"):
        raise ValueError('Choose a photo folder with --photos "Photos" --output "My Atlas" --save')
    if args.output:
        raw["library_dir"] = str(Path(args.output).expanduser().resolve())
    if args.backup_dir:
        raw.setdefault("backup", {})["target_root"] = str(Path(args.backup_dir).expanduser().resolve())
    if args.title is not None:
        raw["title"] = args.title
    if args.geocode is not None:
        raw.setdefault("places", {}).setdefault("geocode", {})["enabled"] = args.geocode

    cfg = resolve_config(path, raw)
    if not Path(cfg["photos_root"]).is_dir():
        raise ValueError(f'Photo folder not found: {cfg["photos_root"]}')
    if cfg["photos_root"] == cfg["library_dir"]:
        raise ValueError("Choose a separate output folder for the atlas.")
    if args.backup and not cfg["backup"]["target_root"]:
        raise ValueError("Choose a backup destination with --backup-dir DIR.")
    return path, raw, cfg


def save_settings(path, raw):
    # Keep user-defined keys and avoid serializing expanded defaults or internal paths.
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as tmp:
        json.dump(raw, tmp, ensure_ascii=False, indent=2)
        tmp.write("\n")
    os.replace(tmp.name, path)


def main(argv=None):
    ap = parser()
    args = ap.parse_args(argv)
    if args.workers < 1:
        ap.error("--workers must be positive")
    try:
        path, raw, cfg = settings(args)
        cmd_update(cfg, args)
        if args.save:
            save_settings(path, raw)
            print("Settings saved in", path)
        print("Open your atlas:", Path(cfg["library_dir"]) / "index.html")
        if args.backup:
            run_sync(cfg)
        if args.apply_plan:
            result = run_sync(cfg, apply_plan_path=args.apply_plan)
            if result["errors"]:
                return 1
    except (OSError, ValueError) as exc:
        ap.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
