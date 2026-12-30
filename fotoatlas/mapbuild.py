"""Build standalone local map pages from photo_points.json."""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import shutil
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from . import cache
from .gpx import attach_gpx_routes, derive_photo_routes, derive_daily_routes

ASSET_DIR = Path(__file__).resolve().parent.parent / "assets"


def album_name(path, strategy="trip_folder"):
    parts = path.replace("\\", "/").split("/")
    if strategy == "top_level":
        raw = parts[0] if parts else "Photos"
    elif len(parts) >= 3:
        raw = parts[1]
    elif len(parts) == 2:
        raw = parts[0]
    else:
        raw = "Photos"
    return raw.strip() or "Unsorted"


def pretty_album(raw):
    name = re.sub(r"^\d{8}[-_ ]*", "", raw).strip()
    name = name.replace("_", " ")
    if not name or name.isdigit():
        return raw
    return name


def _rel_prefix(target, page_dir):
    rel = os.path.relpath(str(target), str(page_dir)).replace(os.sep, "/")
    if rel == ".":
        return ""
    return rel.rstrip("/") + "/"


def _compact_for_years(points, cfg, lib):
    strategy = cfg.get("albums", {}).get("strategy", "trip_folder")
    show_approx_labels = bool(cfg["map"].get("show_approx_labels", True))
    source_root = Path(cfg["photos_root"]).resolve()
    photo_base = source_root.as_uri().rstrip("/") + "/"
    per_year = defaultdict(list)
    for p in points:
        if p.get("lat") is None or p.get("lon") is None or p.get("year") is None:
            continue
        per_year[str(p["year"])].append(p)
    years = {}
    for year in sorted(per_year):
        pts = per_year[year]
        album_meta = {}
        for p in pts:
            raw = album_name(p["path"], strategy)
            entry = album_meta.setdefault(raw, {
                "raw": raw, "display": pretty_album(raw), "count": 0,
                "gps_count": 0, "approx_count": 0, "first": None,
                "last": None, "points": [], "timed_points": [],
                "all_timed_points": [],
            })
            entry["count"] += 1
            if p.get("approx"):
                entry["approx_count"] += 1
            else:
                entry["gps_count"] += 1
            d = p.get("date") or ""
            if d:
                if entry["first"] is None or d < entry["first"]:
                    entry["first"] = d
                if entry["last"] is None or d > entry["last"]:
                    entry["last"] = d
            entry["points"].append((float(p["lat"]), float(p["lon"])))
            if not p.get("approx") and d:
                entry["timed_points"].append((d, p["lat"], p["lon"]))
            if d:
                entry["all_timed_points"].append((d, p["lat"], p["lon"]))
        ordered = sorted(album_meta.values(), key=lambda a: (-a["count"], a["display"].lower()))
        albums = []
        album_index = {}
        for i, a in enumerate(ordered):
            album_index[a["raw"]] = i
            lats = [q[0] for q in a["points"]]
            lons = [q[1] for q in a["points"]]
            albums.append({
                "id": i,
                "name": a["raw"],
                "display": a["display"],
                "count": a["count"],
                "gps_count": a["gps_count"],
                "approx_count": a["approx_count"],
                "first": a["first"],
                "last": a["last"],
                "center": [round(sum(lats) / len(lats), 6), round(sum(lons) / len(lons), 6)],
                "lat": round((min(lats) + max(lats)) / 2, 6),
                "lon": round((min(lons) + max(lons)) / 2, 6),
                "bounds": [
                    [round(min(lats), 6), round(min(lons), 6)],
                    [round(max(lats), 6), round(max(lons), 6)],
                ],
            })
            photo_routes = derive_photo_routes(a.get("timed_points", []))
            if photo_routes:
                albums[-1]["photo_routes"] = photo_routes
            all_timed = a.get("all_timed_points", [])
            all_days = {str(p[0])[:10] for p in all_timed if p and p[0]}
            photo_days = {
                str(point[2])[:10]
                for route in (photo_routes or [])
                for segment in route.get("segments", [])
                for point in segment.get("points", [])
                if len(point) > 2 and point[2]
            }
            if all_days - photo_days:
                daily_routes = derive_daily_routes(a.get("all_timed_points", []))
                if daily_routes:
                    albums[-1]["daily_routes"] = daily_routes
        pts_sorted = sorted(pts, key=lambda p: (p.get("date") or "9999", p["path"]))
        compact = []
        for p in pts_sorted:
            raw = album_name(p["path"], strategy)
            aid = album_index[raw]
            is_approx = bool(p.get("approx"))
            entry = [
                round(float(p["lat"]), 6),
                round(float(p["lon"]), 6),
                (p.get("date") or "")[:10],
                aid,
                1 if p.get("kind") == "video" else 0,
                photo_base + quote(p["path"], safe="/"),
                "",
                quote(p["path"], safe="/"),
                1 if is_approx else 0,
                round(float(p.get("radius_km", 0) or 0), 1) if is_approx else 0,
                p.get("location_label", "") or "",
                p.get("location_confidence", "") if is_approx else "",
                "",
                [aid],
                (p.get("location_label", "") or "") if (is_approx and show_approx_labels) else "",
            ]
            if p.get("kind") == "image":
                digest = hashlib.sha1(p["path"].encode("utf-8")).hexdigest()[:16]
                rel = f"previews/{p['year']}/{digest}.jpg"
                found = cache.existing_artifact(lib / rel)
                entry[6] = found.relative_to(lib).as_posix() if found else ""
            elif p.get("kind") == "video":
                digest = hashlib.sha1(p["path"].encode("utf-8")).hexdigest()[:16]
                rel = f"video_previews/{p['year']}/{digest}.mp4"
                found = cache.existing_artifact(lib / rel)
                entry[6] = found.relative_to(lib).as_posix() if found else ""
            compact.append(entry)
        dates = [p.get("date") for p in pts_sorted if p.get("date")]
        days = len({d[:10] for d in dates})
        lat_all = [float(p["lat"]) for p in pts_sorted]
        lon_all = [float(p["lon"]) for p in pts_sorted]
        years[year] = {
            "year": int(year),
            "count": len(compact),
            "gps_count": sum(1 for p in pts_sorted if not p.get("approx")),
            "approx_count": sum(1 for p in pts_sorted if p.get("approx")),
            "days": days,
            "first": min(dates) if dates else None,
            "last": max(dates) if dates else None,
            "bounds": [
                [round(min(lat_all), 6), round(min(lon_all), 6)],
                [round(max(lat_all), 6), round(max(lon_all), 6)],
            ],
            "albums": albums,
            "points": compact,
        }
    return years


def _render_html(template, assets, payload):
    def read(name):
        return (assets / name).read_text(encoding="utf-8")

    leaflet_css = re.sub(r"url\(images/[^)]*\)", "none", read("leaflet.css"))
    marker_css = read("MarkerCluster.css") + "\n" + read("MarkerCluster.Default.css")
    app_css = (ASSET_DIR / "app.css").read_text(encoding="utf-8")
    app_js = (ASSET_DIR / "app.js").read_text(encoding="utf-8")

    def safe(text):
        return text.replace("</script", "<\\/script")

    payload_js = "window.TRAVEL_DATA = " + json.dumps(
        payload, ensure_ascii=False, separators=(",", ":")
    ) + ";\n"
    basemap_src = (payload.get("asset_prefix") or "") + "offline_basemap.js"
    return (
        template
        .replace("/*__LEAFLET_CSS__*/", leaflet_css)
        .replace("/*__MARKERCLUSTER_CSS__*/", marker_css)
        .replace("/*__APP_CSS__*/", app_css)
        .replace("/*__LEAFLET_JS__*/", safe(read("leaflet.js")))
        .replace("/*__MARKERCLUSTER_JS__*/", safe(read("leaflet.markercluster.js")))
        .replace("/*__HEAT_JS__*/", safe(read("leaflet-heat.js")))
        .replace("__BASEMAP_SRC__", basemap_src)
        .replace("/*__DATA_JS__*/", safe(payload_js))
        .replace("/*__APP_JS__*/", safe(app_js))
    )


def _render_index(per_year, title, year_prefix="", overview_href="all-years.html"):
    cards = []
    for year in sorted(per_year, reverse=True):
        info = per_year[year]
        cards.append(
            f'<a class="year-card" href="{year_prefix}{year}.html">'
            f'<span class="card-year">{year}</span>'
            f'<span class="card-sub">{info["items"]:,} located item(s)</span>'
            f'</a>'
        )
    total = sum(v["items"] for v in per_year.values())
    safe_title = html.escape(title)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<title>{safe_title} · by year</title>
<style>
:root {{ --ink:#1d2733; --muted:#74808f; --line:#eee6dd; --accent:#ff6b5e; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; color:var(--ink); font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","Avenir Next","Segoe UI",Roboto,Helvetica,Arial,sans-serif; background:linear-gradient(180deg,#fffdfb 0%,#f8f3ed 100%); padding:52px 24px 30px; }}
.wrap {{ width:min(960px,100%); margin:0 auto; }}
header {{ margin-bottom:34px; }}
.eyebrow {{ margin:0 0 6px; color:#e15d59; font-size:11px; font-weight:800; letter-spacing:1.8px; text-transform:uppercase; }}
h1 {{ margin:0; font-family:"Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif; font-size:clamp(34px,5vw,48px); line-height:1.05; }}
.lede {{ margin:11px 0 0; max-width:650px; color:#6e7a88; font-size:14.5px; line-height:1.55; }}
.grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(205px,1fr)); gap:15px; }}
.overview-card {{ grid-column:1/-1; display:flex; justify-content:space-between; align-items:center; padding:20px 23px; border-radius:22px; color:#fff; text-decoration:none; background:linear-gradient(120deg,#26384e,#34526a 46%,#9b536d 78%,#dd7a63); }}
.overview-title {{ font-size:24px; font-weight:700; }}
.year-card {{ display:flex; flex-direction:column; gap:4px; min-height:130px; padding:20px 19px; border-radius:20px; text-decoration:none; color:var(--ink); border:1px solid #e8ddd2; background:#fffaf5; }}
.card-year {{ font-family:"Iowan Old Style",Palatino,Georgia,serif; font-size:42px; font-weight:700; line-height:1; }}
.card-sub {{ color:#6f7b88; font-size:13px; }}
footer {{ margin-top:30px; padding-top:17px; border-top:1px solid var(--line); color:#8b949e; font-size:11.5px; line-height:1.5; }}
footer a {{ color:#d65f65; font-weight:650; text-decoration:none; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <p class="eyebrow">Local photo atlas</p>
    <h1>{safe_title}</h1>
    <p class="lede"><strong>One map per year.</strong> Pick a year to open its map, pins and trip folders. {total:,} located item(s) in total.</p>
  </header>
  <main class="grid">
    <a class="overview-card" href="{overview_href}">
      <span class="overview-title">All years together</span>
      <span>{total:,} located item(s) across {len(per_year)} year(s) →</span>
    </a>
    {''.join(cards)}
  </main>
  <footer>
    <span>Generated locally from photo metadata. Nothing is uploaded. Basemap: Natural Earth (public domain), GeoNames (CC BY 4.0), Leaflet.</span>
    <a href="{year_prefix}../site/index.html">Open year explorer →</a>
  </footer>
</div>
</body>
</html>
"""


def prune_unused_previews(years, lib):
    """Delete preview JPEGs and video proxies no longer referenced by the map.

    Renames, removals and deduplication leave old hashed files behind; only
    files referenced by the freshly built map data are kept.
    """
    wanted = set()
    for y in years.values():
        for p in y.get("points", []):
            if len(p) > 6 and p[6]:
                wanted.add(p[6])
    removed = removed_dirs = 0
    for dirname, suffix in (("previews", ".jpg"), ("video_previews", ".mp4")):
        base = lib / dirname
        if not base.is_dir():
            continue
        for f in base.rglob("*"):
            if not f.is_file():
                continue
            if not f.name.lower().endswith(suffix) and cache.conflict_canonical_name(f.name) is None:
                continue
            rel = f.relative_to(lib).as_posix()
            if rel not in wanted:
                # Do not fight the sync client: keep conflict copies when the
                # canonical preview/proxy is referenced by the map.
                canonical = cache.conflict_canonical_name(f.name)
                if canonical and (f.parent / canonical).relative_to(lib).as_posix() in wanted:
                    continue
                try:
                    f.unlink()
                    removed += 1
                except OSError:
                    pass
        for d in sorted((p for p in base.rglob("*") if p.is_dir()),
                        key=lambda p: len(p.parts), reverse=True):
            try:
                d.rmdir()
                removed_dirs += 1
            except OSError:
                pass
    print("pruned unused previews/proxies:", removed, "empty dirs:", removed_dirs, flush=True)
    return removed


def _asset_fingerprint(template_path, assets_dir):
    """Content fingerprint of the page template and embedded web assets."""
    parts = {"template": cache.file_digest(template_path)}
    try:
        for path in sorted(Path(assets_dir).iterdir()):
            if path.is_file():
                parts[path.name] = cache.file_digest(path)
    except OSError:
        pass
    return cache.digest(parts)


def _build_fingerprint(years, title, helper_url, route_summary, raw,
                       source_root, lib, asset_fp):
    """Fingerprint everything that influences the generated map pages.

    The volatile ``generated`` timestamp is deliberately excluded; it is
    reused when this fingerprint matches the previous build.
    """
    return cache.digest({
        "version": 1,
        "years": years,
        "title": title,
        "helper_url": helper_url,
        "route_summary": route_summary,
        "scanned_files": raw.get("total_files_considered"),
        "source_root": str(source_root),
        "library_dir": str(lib),
        "assets": asset_fp,
    })


def run_build(cfg):
    lib = Path(cfg["library_dir"])
    raw = json.loads((lib / "data" / "photo_points.json").read_text(encoding="utf-8"))
    source_root = Path(raw.get("source_root") or cfg["photos_root"]).resolve()
    points = [p for p in raw.get("points", []) if p.get("lat") is not None and p.get("lon") is not None]
    points += [p for p in raw.get("approx_points", []) if p.get("lat") is not None and p.get("lon") is not None]
    years = _compact_for_years(points, cfg, lib)
    title = cfg.get("title") or "My Photo Atlas"
    helper_url = (cfg["map"].get("helper_url") or "").rstrip("/")
    title_html = html.escape(title)
    lib.mkdir(parents=True, exist_ok=True)
    (lib / "data").mkdir(exist_ok=True)
    if not years:
        generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            previous = json.loads((lib / "data" / "travel_data.json").read_text(encoding="utf-8"))
            if previous.get("years") == {} and previous.get("summary") == {} and previous.get("generated"):
                generated = previous["generated"]
        except (OSError, ValueError):
            pass
        message = (
            f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{title_html}</title></head>"
            f"<body style='font-family:-apple-system,sans-serif;padding:40px'><h1>{title_html}</h1>"
            "<p>No located photos yet. Add GPS metadata to photos, configure <code>places.manual</code>, "
            "or add GPS-tagged neighbours in the same folder so approximate places can be inferred.</p></body></html>"
        )
        cache.write_if_changed(lib / "index.html", message)
        cache.write_if_changed(
            lib / "data" / "travel_data.json",
            json.dumps({"generated": generated, "years": {}, "summary": {}}, ensure_ascii=False, indent=2),
        )
        print("no located points; wrote a placeholder index.html", flush=True)
        return {"years": 0, "points": 0}

    route_summary = attach_gpx_routes(cfg, years)
    template_path = ASSET_DIR / "app_template.html"
    assets = ASSET_DIR / "site-assets"
    asset_fp = _asset_fingerprint(template_path, assets)
    build_key = _build_fingerprint(
        years, title, helper_url, route_summary, raw, source_root, lib, asset_fp
    )
    cache_path = lib / "data" / "build_cache.json"
    generated = None
    try:
        previous_cache = json.loads(cache_path.read_text(encoding="utf-8"))
        if previous_cache.get("key") == build_key and previous_cache.get("generated"):
            generated = previous_cache["generated"]
    except (OSError, ValueError):
        pass
    if not generated:
        generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cache.write_json_if_changed(
        cache_path, {"key": build_key, "generated": generated}, indent=2
    )
    basemap = ASSET_DIR / "offline_basemap.js"
    target_basemap = lib / "offline_basemap.js"
    if cache.file_digest(target_basemap) != cache.file_digest(basemap):
        shutil.copy2(str(basemap), str(target_basemap))

    def make_payload(mode, page_dir, asset_prefix):
        return {
            "generated": generated,
            "mode": mode,
            "title": title,
            "asset_prefix": asset_prefix,
            "original_prefix": _rel_prefix(source_root, Path(page_dir)),
            "helper_url": helper_url,
            "summary": {
                "scanned_files": raw.get("total_files_considered"),
                "geotagged_items": sum(1 for p in points if not p.get("approx")),
                "approximate_items": sum(1 for p in points if p.get("approx")),
                "gpx_routes": route_summary.get("routes", 0),
                "first_year": min(int(y) for y in years),
                "last_year": max(int(y) for y in years),
            },
            "years": years,
        }

    full = make_payload("multi", lib / "site", "../")
    cache.write_if_changed(
        lib / "data" / "travel_data.json",
        json.dumps(full, ensure_ascii=False, separators=(",", ":")),
    )
    site = lib / "site"
    site.mkdir(exist_ok=True)
    cache.write_if_changed(
        site / "data.js",
        "window.TRAVEL_DATA = " + json.dumps(full, ensure_ascii=False, separators=(",", ":")) + ";\n",
    )
    template = template_path.read_text(encoding="utf-8")
    html_multi = _render_html(template, assets, full)
    cache.write_if_changed(site / "index.html", html_multi)

    all_payload = dict(full)
    all_payload["mode"] = "all"
    all_payload["asset_prefix"] = ""
    all_payload["original_prefix"] = _rel_prefix(source_root, lib)
    cache.write_if_changed(
        lib / "all-years.html", _render_html(template, assets, all_payload)
    )

    by_year = lib / "by-year"
    by_year.mkdir(exist_ok=True)
    per_year = {}
    for year in sorted(int(y) for y in years):
        ykey = str(year)
        ydata = years[ykey]
        single_payload = {
            "generated": generated,
            "mode": "single",
            "title": title,
            "asset_prefix": "../",
            "original_prefix": _rel_prefix(source_root, by_year),
            "helper_url": helper_url,
            "summary": {
                "scanned_files": raw.get("total_files_considered"),
                "geotagged_items": ydata["gps_count"],
                "approximate_items": ydata["approx_count"],
                "gpx_routes": sum(len(a.get("routes", [])) for a in ydata.get("albums", [])),
                "first_year": year,
                "last_year": year,
            },
            "years": {ykey: ydata},
        }
        page = _render_html(template, assets, single_payload)
        cache.write_if_changed(by_year / f"{year}.html", page)
        per_year[year] = {"items": ydata["count"]}
    cache.write_if_changed(
        by_year / "index.html",
        _render_index(per_year, title, year_prefix="", overview_href="../all-years.html"),
    )
    cache.write_if_changed(
        lib / "index.html",
        _render_index(per_year, title, year_prefix="by-year/", overview_href="all-years.html"),
    )
    removed = prune_unused_previews(years, lib)
    summary = {
        "years": len(years),
        "items": len(points),
        "gpx": route_summary,
        "pruned_previews": removed,
        "by_year": {y: years[str(y)]["count"] for y in sorted(int(k) for k in years)},
    }
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return summary
