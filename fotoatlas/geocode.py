"""Optional offline place lookup using the map's GeoNames and Natural Earth data."""
from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

BASEMAP = Path(__file__).resolve().parent.parent / "assets" / "offline_basemap.js"

# The base map labels countries in English. Accept common local variants too.
COUNTRY_ALIASES = {
    "Switzerland": ("Schweiz", "Suisse", "Svizzera", "Svizra", "CH"),
    "Germany": ("Deutschland", "Allemagne", "Germania"),
    "Austria": ("Österreich", "Autriche"),
    "France": ("Frankreich", "Francia"),
    "Italy": ("Italien", "Italia", "Italie"),
    "Spain": ("Spanien", "España", "Espagne"),
    "Greece": ("Griechenland", "Grece", "Hellas"),
    "United Kingdom": ("UK", "Grossbritannien"),
    "United States of America": ("USA", "United States"),
}


def words(text):
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return tuple(re.findall(r"[^\W\d_]+", text))


def keys(name):
    """Store both Zürich -> zurich and Zürich -> zuerich, without altering 'ue' in other names."""
    name = unicodedata.normalize("NFC", name.casefold())
    return {words(name), words(name.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue"))}


def inside_ring(x, y, ring):
    inside = False
    x0, y0 = ring[-1]
    for x1, y1 in ring:
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0) + x0:
            inside = not inside
        x0, y0 = x1, y1
    return inside


def in_country(point, geometry):
    polygons = geometry["coordinates"]
    if geometry["type"] == "Polygon":
        polygons = [polygons]
    x, y = point["lon"], point["lat"]
    return any(inside_ring(x, y, outer) and not any(inside_ring(x, y, hole) for hole in holes)
               for outer, *holes in polygons)


@lru_cache(maxsize=1)
def _index():
    # Read the data literal only. Never execute JavaScript from the asset.
    raw = BASEMAP.read_text(encoding="utf-8")
    data = json.loads(raw.split("=", 1)[1].strip().rstrip(";"))
    countries, places = {}, {}
    for feature in data["countries"]:
        name = feature["properties"]["name"]
        for alias in (name, *COUNTRY_ALIASES.get(name, ())):
            for key in keys(alias):
                countries[key] = feature["geometry"]
    for point in data["places"]:
        for key in keys(point["name"]):
            if key:
                places.setdefault(key, []).append(point)
    return countries, places


def _matches(tokens, index):
    """Prefer complete multiword names over shorter overlapping names."""
    used = set()
    for length in range(min(8, len(tokens)), 0, -1):
        for start in range(len(tokens) - length + 1):
            span = range(start, start + length)
            key = tokens[start:start + length]
            if key in index and used.isdisjoint(span):
                used.update(span)
                yield key, index[key], span


class Geocoder:
    def __init__(self, places, generic=()):
        self.enabled = (places.get("geocode") or {}).get("enabled") is True
        self.ignored = {key for name in (places.get("ignore_names") or ()) for key in keys(name)}
        self.ignored.update(words(name) for name in generic)
        self.ignored.update({("holiday",), ("holidays",), ("vacation",), ("travel",)})
        self.cache = {}

    def lookup(self, component):
        tokens = words(component)
        if not self.enabled or not tokens or tokens in self.ignored:
            return None
        if tokens not in self.cache:
            self.cache[tokens] = self._resolve(tokens)
        return self.cache[tokens]

    def _resolve(self, tokens):
        countries, places = _index()
        country = None
        remaining = list(tokens)
        for _, geometry, span in _matches(tokens, countries):
            if country is not None and country is not geometry:
                return None
            country = geometry
            for i in span:
                remaining[i] = None

        # Country may precede or follow the locality. Preserve word order within
        # a name such as "San Diego" and do not join words across a country.
        hits = {}
        for key, candidates, _ in _matches(tuple(remaining), places):
            if key in self.ignored or len("".join(key)) < 3:
                continue
            for p in candidates:
                if country is None or in_country(p, country):
                    hits[p["lat"], p["lon"]] = p
        if len(hits) == 1:
            return next(iter(hits.values()))
        return None
