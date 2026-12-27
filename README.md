# Photo Atlas

A local-first photo map and safe backup workflow for Windows, macOS, and Linux.

Your photos stay on your Mac. Photo Atlas reads their metadata, builds a
private offline map, and keeps an external-disk backup in sync without
uploading anything to a cloud service.

## Why Photo Atlas

- **Private by design** — photos and metadata never leave your machine.
- **Works offline** — maps use an embedded vector basemap and run directly
  from `file://`.
- **Safe by default** — backup sync is additive unless you explicitly mark a
  region as a mirror; changed files are archived before replacement.
- **Understands imperfect metadata** — photos with GPS are shown as measured
  locations, while photos without GPS can be located approximately from
  nearby GPS-tagged photos or configured place rules.
- **Configurable** — folders, exclusions, mirror regions, and place rules are
  controlled from one JSON file.

## Pipeline

1. **Snapshot** — freezes the visible media list (path, size, mtime,
   online-only flag). Photos are never copied.
2. **Scan** — reads date and GPS from EXIF (Pillow) or ExifTool; on macOS,
   Spotlight metadata is used as an optional fallback. Photos without GPS are
   conservatively located using GPS-tagged
   neighbours in the same folder and configured place aliases; results remain
   marked as “approximate”.
3. **Previews** — creates small JPEG previews. Originals are never modified.
4. **Build** — builds standalone offline maps (Leaflet plus an embedded vector
   basemap) for each year, plus a year overview.
5. **Sync** — optional reconciliation with a backup target: dry-run plan first,
   then apply. Additive by default; deletion happens only in paths explicitly
   listed in `backup.mirror_globs`.

## Requirements

- Windows, macOS, or Linux with Python 3.9+
- Pillow for image metadata and previews (`pip install -r requirements.txt`)
- ExifTool optional, recommended for video metadata and approximate-GPS writes
- ffmpeg optional for legacy video proxies on every platform; macOS can fall
  back to `avconvert` or VLC

## Quick start

```bash
cp config.example.json config.json
# edit photos_root, library_dir, backup.target_root, and your rules
python -m fotoatlas -c config.json update --workers 2
python -m fotoatlas -c config.json sync
```

`update` generates `library_dir/index.html`, `all-years.html`,
`site/index.html`, and `by-year/<year>.html`. The maps work through `file://`
and offline.

## Configuration

Key fields in `config.json`:

- `photos_root`: root of the photo collection.
- `library_dir`: output folder for `data/`, `previews/`, `site/`, and HTML.
  It may be inside or outside `photos_root`; the folder is automatically
  excluded from scanning and sync.
- `filters.top_level_allow_globs`: which top-level folders feed the map
  (for example `["20??", "Trips"]`). Default: `["*"]`.
- `filters.exclude_globs`: privacy/project exclusions as globs, for example
  `["**/Private/**", "**/Scans/**"]`. Leave empty for none.
- `filters.exclude_dir_names`: additional directory names (exact match/glob).
- `filters.skip_screenshots`: exclude screenshots from the map by default.
- `places.ignore_names`: person names that must never be treated as places.
- `places.manual`: manual places with coordinates and aliases.
- `places.max_anchor_radius_km`: maximum spread allowed before a GPS anchor is
  rejected.
- `backup.target_root`: backup disk or folder.
- `backup.mirror_globs`: the **only** regions where the target is mirrored
  exactly (deleting target files/folders that are absent at the source).
  Examples: `["2025/20250701-Norway/**"]` or `["**/Trip-Iceland/**"]`.
  Empty means never delete.
- `backup.exclude_globs`: additional sync exclusions.
- `previews.fallback_roots`, `video.fallback_roots`: alternative sources (for
  example a local hard disk) when the Mac file is online-only or missing.

## Commands

```bash
# Individual stages
python -m fotoatlas -c config.json snapshot
python -m fotoatlas -c config.json scan
python -m fotoatlas -c config.json previews
python -m fotoatlas -c config.json video-proxies
python -m fotoatlas -c config.json build

# Everything in one run
python -m fotoatlas -c config.json update --workers 2

# Safe synchronization: plan first, then apply
python -m fotoatlas -c config.json sync
python -m fotoatlas -c config.json sync --apply /path/to/backup_plan_YYYYMMDD-HHMMSS.json

# Optional: write approximate GPS into photos (review the plan first)
python -m fotoatlas -c config.json write-approx-gps            # dry run
python -m fotoatlas -c config.json write-approx-gps --apply    # writes EXIF
```

ExifTool only updates photos without existing GPS tags and marks the values as
“approximate”. Nothing is written without `--apply`.

## Sync safety

- The source folder is never modified.
- By default nothing is deleted, because `mirror_globs` is empty.
- Target-only files that are absent at the source are preserved.
- Inside the mirror globs, extra target files and folders are deleted.
- Changed files at the same path are first archived under
  `_smartsync_conflicts/<stamp>/`, then replaced from the source.
- Renamed files with identical content are recognized by basename/stem plus
  size or size plus mtime and renamed in the target instead of being copied
  twice. Content-hash verification is intentionally not part of this fast
  workflow.
- The dry-run plan is written to `library_dir/data/backup_plan_<stamp>.json`.

## Current scope

- Location sources are GPS, folder anchors, and `places.manual`; there is no
  network geocoding.
- No automatic GPX/Timeline import.
- Video proxies need ffmpeg (or VLC/avconvert on macOS).
- Online-only files are not downloaded; they remain unlocated or unverified
  records.
- A signed app bundle and licensing/checkout flow are not included yet.

## Tests

```bash
python tests/test_smoke.py
```

The smoke test creates synthetic photos with EXIF GPS, exercises
Snapshot → Scan → Preview → Build, and tests backup sync including mirror
deletion, conflict archiving, and “no deletion outside mirror globs”.

See `THIRD_PARTY_NOTICES.md` for the map assets and data attributions.
