# Photo Atlas (generic workflow clone)

A local photo travel map with safe external-disk backup. This project is a
generic adaptation of the existing photo-map workflow: the same pipeline and
map UI, but with **no personal paths, names, or special-case rules**. All
exclusions, naming conventions, and mirror regions come from a configuration
file.

## Pipeline

1. **Snapshot** — freezes the visible media list (path, size, mtime,
   online-only flag). Photos are never copied.
2. **Scan** — reads date and GPS from EXIF (Pillow), macOS metadata, or
   ExifTool. Photos without GPS are conservatively located using GPS-tagged
   neighbours in the same folder and configured place aliases; results remain
   marked as “approximate”.
3. **Previews** — creates small JPEG previews. Originals are never modified.
4. **Build** — builds standalone offline maps (Leaflet plus an embedded vector
   basemap) for each year, plus a year overview.
5. **Sync** — optional reconciliation with a backup target: dry-run plan first,
   then apply. Additive by default; deletion happens only in paths explicitly
   listed in `backup.mirror_globs`.

## Configuration

Copy `config.example.json` and adapt it:

```bash
cp config.example.json config.json
```

Key fields:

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

Use Python 3.9+ and Pillow (recommended; `pip install -r requirements.txt`):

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
```

`update` generates `library_dir/index.html`, `all-years.html`,
`site/index.html`, and `by-year/<year>.html`. The maps work through `file://`
and offline.

### Optional: write approximate GPS data into photos

Only after reviewing the plan:

```bash
python -m fotoatlas -c config.json write-approx-gps            # dry run
python -m fotoatlas -c config.json write-approx-gps --apply    # writes EXIF
```

ExifTool only updates photos without existing GPS tags and marks the values as
“approximate”. Nothing is written without `--apply`.

## Sync safety

- The source (Mac) is never modified.
- By default nothing is deleted, because `mirror_globs` is empty.
- Target-only files that are absent at the source are preserved.
- Inside the mirror globs, extra target files and folders are deleted.
- Changed files at the same path are first archived under
  `_smartsync_conflicts/<stamp>/`, then replaced from the source.
- Renamed files with identical content are recognized by basename/stem plus
  size or size plus mtime and renamed in the target instead of being copied
  twice. Content-hash verification is intentionally not part of this fast MVP.
- The dry-run plan is written to `library_dir/data/backup_plan_<stamp>.json`.

## Removed personal rules

The clone contains no hard-coded private folder names, no personal-name
exclusion lists, no fixed country/place lists, and no project-specific paths.
Instead it provides generic, configurable filters and optional manual place
rules. Screenshot detection and the generic online-only safety mechanisms are
preserved.

## Limitations of this MVP

- No network geocoding; only GPS, folder anchors, and `places.manual`.
- No automatic GPX/Timeline import.
- Video proxies use macOS `avconvert`/VLC and run only on macOS.
- Online-only files are not downloaded; they remain unlocated or unverified
  records.
- No finished signed app bundle, licensing, or checkout flow.
- The map UI and offline basemap are generic reused assets; see
  `THIRD_PARTY_NOTICES.md`.

## Tests

```bash
python tests/test_smoke.py
```

The smoke test creates synthetic photos with EXIF GPS, exercises
Snapshot → Scan → Preview → Build, and tests the backup sync including mirror
deletion, conflict archiving, and “no deletion outside mirror globs”.
