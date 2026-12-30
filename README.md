# Photo Atlas

Photo Atlas turns your existing photo folders into an interactive offline map
on Windows, macOS and Linux. It can also keep a backup in sync on another disk.

> **Built with DeepSeek.**

## Features

- Reads capture dates and GPS coordinates from photo and video metadata.
- Shows GPS-located media on an interactive map, grouped by year and album.
- Builds an approximate location for media without GPS when nearby
  GPS-tagged photos, the same trip day in another subfolder, or configured
  place rules provide a reliable anchor.
- Generates browser-friendly JPEG previews and compact local H.264/AAC video
  previews (small enough for every browser and safe to keep offline).
- Removes previews and video proxies that are no longer referenced after
  renames, removals, date corrections or deduplication.
- Creates standalone offline maps for each year and a combined all-years map.
- Displays GPX trip routes, but only for albums that actually have a matching
  GPX file.
- Falls back to a dashed GPS photo sequence for albums without GPX when at
  least two measured-GPS photos can be ordered by capture time.
- Falls back to a dotted approximate daily sequence when an album has dated
  approximate locations but no measured GPS.
- Keeps a backup folder or disk in sync with a dry-run plan before changes.
- Supports additive backups, configurable mirror regions, and conflict
  archiving.
- Uses one JSON configuration file for folders, filters, place rules, and
  backup behavior.

## Requirements

- Python 3.9 or newer
- Pillow (`pip install -r requirements.txt`)
- ExifTool recommended for video metadata and approximate-GPS writes
- ffmpeg recommended for compact video previews on any platform
- On macOS, `avconvert`, VLC, `sips`, and `mdls` can be used as optional
  platform fallbacks

## Installation and quick start

> [!IMPORTANT]
> **The main output is `index.html`, the start page for your photo atlas.**
> Step 3 builds the atlas from your photos. Step 4 shows you where to open it.

### 1. Open the project folder

Open Terminal (macOS or Linux) or PowerShell (Windows). Choose a folder where
you want to keep the program, for example your Documents folder. Run these
commands there to download Photo Atlas and enter the new `fotoatlas` folder.

```bash
git clone https://github.com/shhschilling/fotoatlas.git
cd fotoatlas
```

**Using the GitHub source ZIP?** Extract it and open a terminal in the extracted
folder instead. For example, if you extracted it in Downloads, run
`cd ~/Downloads/fotoatlas-main` on macOS or Linux, or
`cd "$HOME\Downloads\fotoatlas-main"` in PowerShell.

Run `ls` to check your location. You should see [config.example.json](config.example.json),
`requirements.txt`, `update.sh` and `update.ps1` together. Stay in this folder
for the remaining steps. Your photos can stay wherever they are.

### 2. Install the dependencies

Run the command for your system from the project folder.

**macOS or Linux**

```bash
python3 -m pip install -r requirements.txt
```

**Windows PowerShell**

```powershell
python -m pip install -r requirements.txt
```

### 3. Choose your folders and build the atlas

Replace the first path with your photo collection and the second with a folder
for the atlas. Keep the quotation marks around each path, especially if it
contains spaces. The script creates the output folder and saves your choices
with `--save` (PowerShell `-Save`). You can skip editing JSON entirely.

**macOS or Linux**

```bash
./update.sh --photos "$HOME/Pictures/Photos" --output "$HOME/Documents/PhotoAtlas" --save
```

**Windows PowerShell**

```powershell
.\update.ps1 -Photos "$HOME\Pictures\Photos" -Output "$HOME\Documents\PhotoAtlas" -Save
```

**Older photos without GPS?** Add `--geocode` (PowerShell `-Geocode`) to the
command above to [look up folder names offline](#find-places-from-folder-names-optional).
This feature is off by default.

### 4. Double-click `index.html` to open your atlas

The script prints the full path to **`index.html`** when the build finishes.
Open the output folder in Finder or File Explorer and **double-click
`index.html`**. With the example above, look in **Documents → PhotoAtlas**.

Your browser opens the start page. Click **All years together** to see your
photos on one world map, or select a year to explore its trips. Click a pin
to see the photos. Keep the generated files and folders together so the maps
and previews work offline.

### 5. Refresh the atlas or change settings

After saving your folders, run `./update.sh` (PowerShell `.\update.ps1`) from the
project folder whenever you add photos. Use these options to change the next
build. Add `--save` or `-Save` to keep changed settings for future builds.

| macOS or Linux | Windows PowerShell | Effect |
| --- | --- | --- |
| `--photos DIR` | `-Photos DIR` | Read photos from this folder. |
| `--output DIR` | `-Output DIR` | Create the atlas and previews here. |
| `--title "My trips"` | `-Title "My trips"` | Name the atlas. |
| `--geocode` | `-Geocode` | Use place names in folders for photos without GPS. |
| `--no-geocode` | `-NoGeocode` | Turn off that lookup. |
| `--backup-dir DIR` | `-BackupDir DIR` | Set the backup destination. |
| `--save` | `-Save` | Remember folder, title and geocoding settings in `config.json`. |
| `--config FILE` | `-Config FILE` | Use another settings file. Add the save option to create it. |
| `--workers 4` | `-Workers 4` | Use four preview workers for this run. |
| `--backup` | `-Backup` | Generate a backup plan for review (dry run). |
| `--apply-plan FILE` | `-ApplyPlan FILE` | Apply a reviewed plan to the destination recorded in it. |
| `--help` | `-Help` | Show available options. |

Building a map leaves your backup alone. Backup actions are never saved.

Runs are incremental and idempotent: when no photos, settings or assets changed,
the existing snapshot and scan cache are reused and generated pages are not
rewritten. Changes are detected with content fingerprints rather than build
timestamps, and preview/proxy writers also recognise sync-client conflict copies
(e.g. `name.jpg (2026-12-30 10:00:00 +0000)`), so synced folders do not cause
endless re-conversion.

## Commands

```bash
# All map updates through one script
./update.sh
./update.sh --backup

# Run individual stages
python -m fotoatlas -c config.json snapshot
python -m fotoatlas -c config.json scan
python -m fotoatlas -c config.json previews
python -m fotoatlas -c config.json video-proxies
python -m fotoatlas -c config.json video-proxies --force   # rebuild existing proxies with the compact profile
python -m fotoatlas -c config.json build

# Run the whole map pipeline
python -m fotoatlas -c config.json update --workers 2

# Create a backup plan (dry run)
python -m fotoatlas -c config.json sync

# Apply a previously generated plan
python -m fotoatlas -c config.json sync --apply /path/to/backup_plan_YYYYMMDD-HHMMSS.json

# Optional: write marked approximate GPS coordinates into photo files
python -m fotoatlas -c config.json write-approx-gps
python -m fotoatlas -c config.json write-approx-gps --apply
```

`write-approx-gps` is a dry run unless `--apply` is passed. ExifTool only updates
photos without existing GPS tags and marks the written values as approximate.

## Configuration

The save option creates or updates `config.json` beside the scripts and keeps
your other settings. For advanced rules, see [config.example.json](config.example.json).
Relative paths on the command line start in your current folder. Relative paths
inside a settings file start in the folder containing that file.

- `title`: name shown in generated pages.
- `photos_root`: root folder of the photo collection.
- `library_dir`: output folder for data, previews, and map pages.
- `filters.top_level_allow_globs`: top-level folders included in the map.
- `filters.exclude_globs`: path globs excluded from the map and backup.
- `filters.exclude_dir_names`: additional excluded directory names.
- `filters.include_extensions`: media extensions; empty uses the built-in list.
- `filters.skip_screenshots`: skip screenshots when true.
- `places.ignore_names`: names that must not be treated as places.
- `places.manual`: places with aliases, coordinates, radius, and confidence.
- `places.geocode.enabled`: look up folder names offline when other methods
  leave a photo unlocated. Defaults to `false`.
- `places.max_anchor_radius_km`: maximum GPS-anchor spread for approximate
  placement.
- `backup.target_root`: backup disk or folder.
- `backup.mirror_globs`: paths mirrored exactly in the backup target.
- `backup.exclude_globs`: additional backup exclusions.
- `previews.fallback_roots`: alternate locations for preview sources.
- `video.fallback_roots`: alternate locations for video proxy sources.
- `gpx.enabled`: enable or disable GPX route import.
- `gpx.roots`: folders searched recursively for `.gpx` files. Empty means
  `photos_root`.
- `gpx.mappings`: explicit GPX files for albums, e.g.
  `{"file": "/path/track.gpx", "year": "2025", "album": "20250701-Norway"}`.
- `gpx.max_gap_hours`: split a GPX segment when the time gap is larger.

## Find places from folder names (optional)

After saving your folders in step 3, try a single build with offline
geocoding. Your original photos and saved settings stay unchanged.

**macOS or Linux**

```bash
./update.sh --geocode
```

**Windows PowerShell**

```powershell
.\update.ps1 -Geocode
```

To enable it for future builds, run `./update.sh --geocode --save` or
`.\update.ps1 -Geocode -Save`. To turn it off again, run
`./update.sh --no-geocode --save` or `.\update.ps1 -NoGeocode -Save`.

Use a town, region and country when you know them. **The order is up to you.**
Even a town on its own can work. Dates, punctuation, repeated spaces, accents
and German umlaut spellings are handled automatically.

| Folder name | Approximate location |
| --- | --- |
| `Zurich`, `Zürich`, `Zurich-Schweiz`, `Schweiz-Zuerich` | Zürich |
| `20250710_CH_Aargau_Baden`, `Baden-Schweiz` | Baden in Switzerland |
| `Österreich, Baden` | Baden in Austria |
| `Baden` | Unresolved because several places match |

Photo Atlas checks folders from the innermost outwards, after the existing
manual and GPS-based rules. It matches whole place names in the bundled GeoNames
data and uses recognized countries to narrow the results with Natural Earth
boundaries. Keep words within a name together, as in `New York City`. Region
labels may be useful to readers but the offline data has no regional boundaries.
If several towns match, put their photos in separate folders or use
`places.manual`. Use `places.ignore_names` to exclude misleading names.

The lookup runs locally and sends no folder names or photos to a server.
Results are marked approximate (`folder-geocode`) and use the town's coordinates.
A scan leaves original files untouched.

## GPX routes

GPX routes are optional. Photo Atlas searches `gpx.roots` for `.gpx` files and
maps them to trips in two ways:

- A GPX file placed inside a trip folder automatically belongs to that album.
- A file elsewhere can be assigned explicitly in `gpx.mappings`.

Routes are only drawn while an album with a matching GPX route is selected.
Albums without GPX stay unchanged. Tracks are split by track segment, calendar
day, and `gpx.max_gap_hours`; arrows show the travel direction. Route lines
appear only when the corresponding trip is active, so the normal year view
stays uncluttered.

If an album has no GPX file, Photo Atlas can derive a **GPS photo sequence**
from measured-GPS photos in that album. Photos are ordered by capture time and
split by calendar day and `gpx.max_gap_hours`. These fallback routes are drawn
as dashed purple lines and only appear when the album is selected. GPX routes
take precedence, and approximate (non-measured) locations are not connected.
Albums with a GPX or GPS sequence show a small `GPX` or `GPS` badge.

When an album has dated located points on days not covered by its measured-GPS
sequence, Photo Atlas adds a dotted teal **approximate daily sequence** using
the median location of each day. This can supplement sparse GPS as well as
albums without GPS entirely. It is only a chronological itinerary of the
known places, not a measured route. Pure GPS albums whose sequence already
covers every located day get no extra daily line. Albums with a daily line
show a small `≈` badge; GPX routes still take precedence.

## Backup behavior

The backup command first writes a dry-run plan and then applies that plan when
requested.

- Rename-aware and duplicate-free: old renamed folders and duplicate target
  copies are removed once the newer source-named target exists; files are moved
  to their new names instead of being copied again. A renamed folder with
  slightly more location info in its name is therefore renamed on the target,
  not duplicated. Pure target-only files outside mirror rules are preserved.
- Online-only source files (e.g. OneDrive placeholders) are never opened,
  hashed, or copied; copy/update entries for them are skipped until they are
  local, and plans refuse to run against a missing or empty target.
- Mirror rules: paths matching `backup.mirror_globs` are mirrored exactly, so
  extra target files and folders in those regions are removed.
- Changed files at an existing path are archived under
  `_smartsync_conflicts/<stamp>/` before the replacement is copied.
- Renamed files with matching content are recognized by name/stem, size,
  modification time, or a small metadata-size difference in the same year and
  moved into their new path instead of being duplicated.
- Plans and results are stored under `library_dir/data/`.

## Tests

```bash
python tests/test_smoke.py
```

The smoke test creates synthetic photos with EXIF GPS metadata and exercises
the full workflow: snapshot, scan, preview, video proxy stage, map build, and
backup sync. It checks mirror deletion, additive preservation, renaming,
obsolete-folder cleanup, and conflict archiving.

## Credits

Developed with assistance from DeepSeek.

## License

PolyForm Noncommercial License 1.0.0 — see [LICENSE](LICENSE).
Commercial use is not permitted under this license.

## Third-party notices

See `THIRD_PARTY_NOTICES.md` for map asset and basemap attributions.
