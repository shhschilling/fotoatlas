(function () {
  'use strict';

  var DATA = window.TRAVEL_DATA;
  if (DATA && DATA.android_export) document.documentElement.classList.add('android-export');
  // Served over LAN/Internet: Mac's loopback original-file helper and local
  // originals are not reachable from the phone browser.
  var REMOTE_VIEW = /^https?:$/.test(location.protocol) &&
    !/^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname);
  var $ = function (id) { return document.getElementById(id); };
  var SINGLE = DATA && DATA.mode === 'single';
  var nf = new Intl.NumberFormat('en-US');
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  var MONTHS_LONG = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

  if (!DATA || !DATA.years || !window.L) {
    var loadingEl = $('loading');
    if (loadingEl) loadingEl.innerHTML = '<span>Could not load the map data.</span>';
    return;
  }

  /* ---------------- formatting helpers ---------------- */
  function parts(iso) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || '');
    if (!m) return null;
    return { y: +m[1], m: +m[2], d: +m[3] };
  }
  function fmtFullDate(iso) {
    var p = parts(iso);
    return p ? p.d + ' ' + MONTHS_LONG[p.m - 1] + ' ' + p.y : 'Date unknown';
  }
  function fmtShort(iso) {
    var p = parts(iso);
    return p ? p.d + ' ' + MONTHS[p.m - 1] : '';
  }
  function fmtRange(first, last) {
    var a = parts(first), b = parts(last || first);
    if (!a) return '';
    if (!b) b = a;
    if (a.y === b.y && a.m === b.m && a.d === b.d) return fmtShort(first) + (a.d === b.d ? ' ' + a.y : '');
    if (a.y === b.y && a.m === b.m) return a.d + '–' + b.d + ' ' + MONTHS[b.m - 1];
    var left = fmtShort(first), right = fmtShort(last || first);
    return left + ' – ' + right + (a.y !== b.y ? ' ' + b.y : '');
  }
  function escapeHtml(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function hashHue(s) {
    var h = 0;
    for (var i = 0; i < s.length; i++) h = ((h << 5) - h + s.charCodeAt(i)) | 0;
    return Math.abs(h) % 360;
  }
  function previewUrl(p) {
    // p[6] is relative to the atlas output root; pages in subfolders add "../".
    return (DATA.asset_prefix || '') + p[6];
  }
  function originalUrl(p) {
    // p[7] is relative to Fotos. Prefer the loopback helper, which opens the
    // untouched original in native Preview/VLC (Safari blocks direct
    // file:// links to originals outside the map folder). Fall back to a
    // relative link if no helper URL is embedded.
    var rel = p[7] || '';
    if (DATA.helper_url && rel) {
      var raw = rel;
      try { raw = decodeURIComponent(rel); } catch (ignore) {}
      return DATA.helper_url.replace(/\/$/, '') + '/open?path=' + encodeURIComponent(raw);
    }
    return (DATA.original_prefix || '') + rel;
  }

  /* ---------------- views: one per year plus a combined "All years" view ---------------- */
  var YEAR_KEYS = Object.keys(DATA.years).map(Number).sort(function (a, b) { return b - a; });
  var ALL = {
    year: 'all', count: 0, days: 0, albums: [], points: [],
    first: null, last: null, bounds: null
  };
  function pointAlbumIndices(p) { return (p[13] && p[13].length) ? p[13] : [p[3]]; }
  YEAR_KEYS.forEach(function (y) {
    var view = DATA.years[String(y)];
    view.albums.forEach(function (a) {
      a.key = y + '|' + a.id;
      a.year = y;
      a.hue = hashHue(a.name);
    });
  });
  YEAR_KEYS.slice().reverse().forEach(function (y) {
    var view = DATA.years[String(y)];
    var offset = ALL.albums.length;
    view.albums.forEach(function (a) {
      ALL.albums.push({
        id: ALL.albums.length, name: a.name, display: a.display, count: a.count,
        first: a.first, last: a.last, center: a.center, bounds: a.bounds,
        key: a.key, year: y, hue: a.hue, selection: a.selection,
        routes: a.routes || null, photo_routes: a.photo_routes || null,
        daily_routes: a.daily_routes || null
      });
    });
    view.points.forEach(function (p) {
      var copy = p.slice();
      copy[3] = offset + p[3];
      copy[13] = (p[13] || [p[3]]).map(function (i) { return offset + i; });
      ALL.points.push(copy);
    });
    ALL.count += view.count;
    ALL.days += view.days;
    if (view.first && (ALL.first === null || view.first < ALL.first)) ALL.first = view.first;
    if (view.last && (ALL.last === null || view.last > ALL.last)) ALL.last = view.last;
    if (!ALL.bounds) ALL.bounds = [[view.bounds[0][0], view.bounds[0][1]], [view.bounds[1][0], view.bounds[1][1]]];
    else {
      ALL.bounds[0][0] = Math.min(ALL.bounds[0][0], view.bounds[0][0]);
      ALL.bounds[0][1] = Math.min(ALL.bounds[0][1], view.bounds[0][1]);
      ALL.bounds[1][0] = Math.max(ALL.bounds[1][0], view.bounds[1][0]);
      ALL.bounds[1][1] = Math.max(ALL.bounds[1][1], view.bounds[1][1]);
    }
  });
  // Display albums of the combined view from most to least photographed.
  // ALL.points currently holds the pre-sort album indices, so remap those too.
  (function remapAllAlbumIds() {
    var old = ALL.albums.slice();
    var combined = [];
    var combinedIndex = {};
    var selectionIndex = {};
    old.forEach(function (a, i) {
      if (a.selection && a.name) {
        if (!Object.prototype.hasOwnProperty.call(selectionIndex, a.name)) {
          selectionIndex[a.name] = combined.length;
          combined.push(Object.assign({}, a, { key: 'selection|' + a.name }));
        } else {
          var target = combined[selectionIndex[a.name]];
          target.count += a.count;
          if (a.first && (!target.first || a.first < target.first)) target.first = a.first;
          if (a.last && (!target.last || a.last > target.last)) target.last = a.last;
          if (a.bounds) {
            target.bounds[0][0] = Math.min(target.bounds[0][0], a.bounds[0][0]);
            target.bounds[0][1] = Math.min(target.bounds[0][1], a.bounds[0][1]);
            target.bounds[1][0] = Math.max(target.bounds[1][0], a.bounds[1][0]);
            target.bounds[1][1] = Math.max(target.bounds[1][1], a.bounds[1][1]);
          }
        }
        combinedIndex[i] = selectionIndex[a.name];
      } else {
        combinedIndex[i] = combined.length;
        combined.push(a);
      }
    });
    combined.forEach(function (a) {
      if (a.selection && a.bounds) {
        a.center = [(a.bounds[0][0] + a.bounds[1][0]) / 2, (a.bounds[0][1] + a.bounds[1][1]) / 2];
        a.lat = a.center[0];
        a.lon = a.center[1];
      }
    });
    var newIndex = {};
    var sorted = combined.slice().sort(function (a, b) { return b.count - a.count || a.display.localeCompare(b.display); });
    sorted.forEach(function (a, i) { newIndex[combined.indexOf(a)] = i; a.id = i; });
    ALL.points.forEach(function (p) {
      var oldIds = (p[13] || [p[3]]).slice();
      p[3] = newIndex[combinedIndex[p[3]]];
      p[13] = oldIds.map(function (i) { return newIndex[combinedIndex[i]]; });
    });
    ALL.albums = sorted;
  })();
  // A photo that appears in two different years is still one preview: merge
  // the cross-year copies in the combined view and keep all album references.
  (function mergeAllPreviewDuplicates() {
    var byKey = {}, out = [];
    ALL.points.forEach(function (p) {
      if (p[12] && byKey[p[12]]) {
        var rep = byKey[p[12]], set = {};
        pointAlbumIndices(rep).concat(pointAlbumIndices(p)).forEach(function (i) { set[i] = true; });
        rep[13] = Object.keys(set).map(Number).sort(function (a, b) { return a - b; });
      } else {
        if (p[12]) byKey[p[12]] = p;
        out.push(p);
      }
    });
    ALL.points = out;
    ALL.count = out.length;
    var days = {};
    out.forEach(function (p) { if (p[2]) days[p[2].slice(0, 10)] = true; });
    ALL.days = Object.keys(days).length;
  })();

  var START_ALL = DATA.mode === 'all';
  var state = { year: START_ALL ? 'all' : String(YEAR_KEYS[0]), albumKey: null, heat: true, pins: true, labels: true, base: 'day' };

  function activeView() { return state.year === 'all' ? ALL : DATA.years[state.year]; }
  function activeAlbum(view) {
    if (!state.albumKey) return null;
    for (var i = 0; i < view.albums.length; i++) if (view.albums[i].key === state.albumKey) return view.albums[i];
    return null;
  }
  function visiblePoints(view) {
    var album = activeAlbum(view);
    if (!album) return view.points;
    return view.points.filter(function (p) {
      return pointAlbumIndices(p).some(function (i) { return view.albums[i].key === album.key; });
    });
  }
  function pointAlbumNames(view, p) {
    var seen = {}, out = [];
    pointAlbumIndices(p).forEach(function (i) {
      var a = view.albums[i];
      if (a && !seen[a.key]) { seen[a.key] = true; out.push(a.display); }
    });
    return out.join(' · ');
  }
  function pointYears(view, p) {
    var seen = {}, out = [];
    pointAlbumIndices(p).forEach(function (i) {
      var a = view.albums[i];
      if (a && !seen[a.year]) { seen[a.year] = true; out.push(a.year); }
    });
    return out.sort().join(', ');
  }

  /* ---------------- Leaflet setup ---------------- */
  var map = L.map('map', { zoomControl: false, minZoom: 1, maxZoom: 18, zoomSnap: 0.25, worldCopyJump: false });
  map.attributionControl.setPrefix('');
  var mapEl = $('map');
  L.control.zoom({ position: 'bottomright', zoomInTitle: 'Zoom in', zoomOutTitle: 'Zoom out' }).addTo(map);

  /* ---------------- Fully local vector basemap (Natural Earth, embedded) ----------------
     No tile server is contacted. Land, borders, lakes, rivers and labels are drawn
     from public-domain Natural Earth data shipped inside this page. */
  var GROUND = window.OFFLINE_BASEMAP || { countries: [], lakes: [], rivers: [], places: [] };
  map.createPane('basemapPane');
  map.getPane('basemapPane').style.zIndex = 210;
  map.getPane('basemapPane').style.pointerEvents = 'none';
  map.createPane('basemapLabelPane');
  map.getPane('basemapLabelPane').style.zIndex = 460;
  map.getPane('basemapLabelPane').style.pointerEvents = 'none';
  map.createPane('placeLabelPane');
  map.getPane('placeLabelPane').style.zIndex = 560;
  map.getPane('placeLabelPane').style.pointerEvents = 'none';
  var basemapRenderer = L.canvas({ pane: 'basemapPane', padding: 0.5 });
  var countryLayer = L.geoJSON({ type: 'FeatureCollection', features: GROUND.countries }, {
    pane: 'basemapPane', renderer: basemapRenderer, interactive: false
  }).addTo(map);
  var lakeLayer = L.geoJSON({ type: 'FeatureCollection', features: GROUND.lakes }, {
    pane: 'basemapPane', renderer: basemapRenderer, interactive: false
  }).addTo(map);
  var riverLayer = L.geoJSON({ type: 'FeatureCollection', features: GROUND.rivers }, {
    pane: 'basemapPane', renderer: basemapRenderer, interactive: false
  }).addTo(map);
  var adminLayer = L.geoJSON({ type: 'FeatureCollection', features: GROUND.admin1 || [] }, {
    pane: 'basemapPane', renderer: basemapRenderer, interactive: false, className: 'bm-admin'
  }).addTo(map);

  var THEMES = {
    day: {
      water: '#cfe4e9', land: '#f6f0e5', border: '#cdbfae', borderWidth: 0.7,
      lake: '#c5dfe6', lakeBorder: '#a7cbd4', river: '#93c2ce', riverWidth: 0.8,
      countryLabel: '#77838f', countryHalo: 'rgba(253,250,244,.94)',
      cityLabel: '#435465', cityHalo: 'rgba(253,250,244,.96)', cityDot: '#687b8d'
    },
    night: {
      water: '#0c1727', land: '#19273a', border: '#33475e', borderWidth: 0.72,
      lake: '#112238', lakeBorder: '#294962', river: '#2b5a78', riverWidth: 0.85,
      countryLabel: '#7f95ab', countryHalo: 'rgba(10,20,34,.88)',
      cityLabel: '#b6c8d8', cityHalo: 'rgba(10,20,34,.92)', cityDot: '#8ca8c0'
    }
  };

  var countryLabels = [];
  var cityLabelLayer = L.layerGroup().addTo(map);
  var cityMarkerCache = {};

  function makeCityMarker(c) {
    var rank = Math.max(0, Math.min(10, Number(c.rank) || 8));
    var marker = L.marker([c.lat, c.lon], {
      pane: 'basemapLabelPane', interactive: false, keyboard: false,
      icon: L.divIcon({
        className: 'bm-label bm-city-label rank-' + rank + (c.capital ? ' is-capital' : ''),
        html: '<span><i></i>' + escapeHtml(c.name) + '</span>', iconSize: null
      })
    });
    marker._labelMeta = { min: Number(c.min) || 5 };
    return marker;
  }

  function makeBasemapLabels() {
    countryLabels = [];
    GROUND.countries.forEach(function (c) {
      var cp = c.properties || c;
      if (!isFinite(cp.lx) || !isFinite(cp.ly) || !cp.name) return;
      var rank = Math.max(1, Math.min(6, Number(cp.rank) || 6));
      var marker = L.marker([cp.ly, cp.lx], {
        pane: 'basemapLabelPane', interactive: false, keyboard: false,
        icon: L.divIcon({ className: 'bm-label bm-country-label rank-' + rank, html: '<span>' + escapeHtml(cp.name) + '</span>', iconSize: null })
      });
      marker._labelMeta = { min: Number(cp.min) || 0, max: Number(cp.max) || 10 };
      marker.addTo(map);
      countryLabels.push(marker);
    });
  }

  function updateCityLabels() {
    var zoom = map.getZoom();
    if (!isFinite(zoom)) return;
    var bounds = map.getBounds().pad(0.2);
    var candidates = [];
    GROUND.places.forEach(function (c, idx) {
      if (!isFinite(c.lat) || !isFinite(c.lon) || !c.name) return;
      if (zoom + 0.01 < (Number(c.min) || 5)) return;
      if (!bounds.contains([c.lat, c.lon])) return;
      candidates.push({
        idx: idx, c: c,
        point: map.latLngToContainerPoint([c.lat, c.lon])
      });
    });
    candidates.sort(function (a, b) {
      var ac = a.c.capital ? 0 : 1, bc = b.c.capital ? 0 : 1;
      return (ac - bc) || (a.c.rank - b.c.rank) || (b.c.pop - a.c.pop);
    });
    var cap = zoom >= 14 ? 50 : zoom >= 12 ? 80 : zoom >= 10 ? 120 : 180;
    var cellW = 64, cellH = 22;
    var grid = {};
    var active = {};
    var count = 0;
    candidates.forEach(function (item) {
      if (count >= cap) return;
      var c = item.c, pt = item.point;
      var w = Math.min(170, c.name.length * 5.2 + 26);
      var x0 = Math.floor((pt.x - w / 2) / cellW);
      var x1 = Math.floor((pt.x + w / 2) / cellW);
      var y0 = Math.floor((pt.y - 10) / cellH);
      var y1 = Math.floor((pt.y + 10) / cellH);
      var conflict = false;
      for (var gx = x0; gx <= x1 && !conflict; gx++) {
        for (var gy = y0; gy <= y1 && !conflict; gy++) {
          var bucket = grid[gx + '|' + gy];
          if (!bucket) continue;
          for (var k = 0; k < bucket.length; k++) {
            var q = bucket[k];
            if (Math.abs(pt.x - q.x) < (w + q.w) / 2 + 5 && Math.abs(pt.y - q.y) < 19) {
              conflict = true;
              break;
            }
          }
        }
      }
      if (conflict) return;
      active[item.idx] = true;
      count++;
      for (var gx2 = x0; gx2 <= x1; gx2++) {
        for (var gy2 = y0; gy2 <= y1; gy2++) {
          var key = gx2 + '|' + gy2;
          if (!grid[key]) grid[key] = [];
          grid[key].push({ x: pt.x, y: pt.y, w: w });
        }
      }
    });
    Object.keys(active).forEach(function (k) {
      var idx = Number(k);
      var marker = cityMarkerCache[idx];
      var c = GROUND.places[idx];
      if (!marker) {
        marker = makeCityMarker(c);
        cityMarkerCache[idx] = marker;
      }
      if (!cityLabelLayer.hasLayer(marker)) cityLabelLayer.addLayer(marker);
    });
    Object.keys(cityMarkerCache).forEach(function (k) {
      if (!active[k]) {
        var marker = cityMarkerCache[k];
        if (cityLabelLayer.hasLayer(marker)) cityLabelLayer.removeLayer(marker);
      }
    });
  }

  function updateOfflineLabels() {
    var zoom = map.getZoom();
    if (!isFinite(zoom)) return;
    countryLabels.forEach(function (m) {
      var el = m.getElement();
      if (!el) return;
      var meta = m._labelMeta;
      var show = zoom >= meta.min - 0.01 && zoom <= meta.max + 0.01;
      el.classList.toggle('bm-label-hidden', !show);
    });
    updateCityLabels();
  }

  function updateAdminVisibility() {
    var show = map.getZoom() >= 4;
    if (show && !map.hasLayer(adminLayer)) adminLayer.addTo(map);
    if (!show && map.hasLayer(adminLayer)) map.removeLayer(adminLayer);
  }

  function applyTheme(name) {
    var t = THEMES[name] || THEMES.day;
    mapEl.classList.toggle('base-day', name === 'day');
    mapEl.classList.toggle('base-night', name === 'night');
    mapEl.style.setProperty('--bm-water', t.water);
    mapEl.style.setProperty('--bm-country', t.countryLabel);
    mapEl.style.setProperty('--bm-country-halo', t.countryHalo);
    mapEl.style.setProperty('--bm-city', t.cityLabel);
    mapEl.style.setProperty('--bm-city-halo', t.cityHalo);
    mapEl.style.setProperty('--bm-dot', t.cityDot);
    countryLayer.setStyle({ fillColor: t.land, fillOpacity: 1, color: t.border, weight: t.borderWidth, opacity: 1 });
    lakeLayer.setStyle({ fillColor: t.lake, fillOpacity: 1, color: t.lakeBorder, weight: 0.6, opacity: 1 });
    riverLayer.setStyle({ color: t.river, weight: t.riverWidth, opacity: 1, fill: false });
    adminLayer.setStyle({ color: t.border, weight: 0.45, opacity: 0.55, fill: false });
  }
  makeBasemapLabels();
  applyTheme(state.base);
  map.on('zoomend', updateOfflineLabels);
  map.on('zoomend', updateAdminVisibility);
  map.on('moveend', updateCityLabels);
  map.on('zoomend', schedulePlaceLabels);
  map.on('moveend', schedulePlaceLabels);
  updateAdminVisibility();

  var heatLayer = L.heatLayer([], {
    radius: 28,
    blur: 22,
    maxZoom: 18,
    max: 6.0,
    minOpacity: 0.24,
    gradient: {
      0.0: 'rgba(37, 99, 235, 0)',
      0.14: '#3b82f6',
      0.32: '#2563eb',
      0.5: '#4f46e5',
      0.68: '#7c3aed',
      0.84: '#a855f7',
      1.0: '#c026d3'
    }
  });

  var pinsLayer = L.markerClusterGroup({
    showCoverageOnHover: false,
    zoomToBoundsOnClick: true,
    spiderfyOnMaxZoom: false,
    removeOutsideVisibleBounds: true,
    animate: true,
    animateAddingMarkers: false,
    maxClusterRadius: 54
  });

  map.createPane('routePane');
  map.getPane('routePane').style.zIndex = 330;
  map.getPane('routePane').style.pointerEvents = 'none';
  map.createPane('routeArrowPane');
  map.getPane('routeArrowPane').style.zIndex = 340;
  map.getPane('routeArrowPane').style.pointerEvents = 'none';
  var routeLayer = L.layerGroup().addTo(map);

  var photoIcon = L.divIcon({
    className: 'photo-dot-wrap',
    html: '<div class="photo-dot-inner"></div>',
    iconSize: [14, 14], iconAnchor: [7, 7], popupAnchor: [0, -7]
  });
  var videoIcon = L.divIcon({
    className: 'photo-dot-wrap is-video',
    html: '<div class="photo-dot-inner"></div>',
    iconSize: [14, 14], iconAnchor: [7, 7], popupAnchor: [0, -7]
  });
  var approximateIcon = L.divIcon({
    className: 'photo-dot-wrap is-approx',
    html: '<div class="photo-dot-inner">≈</div>',
    iconSize: [19, 19], iconAnchor: [9.5, 9.5], popupAnchor: [0, -9.5]
  });

  function dominantPlaceLabel(points, minShare) {
    var counts = {}, total = 0, best = '', bestN = 0;
    for (var i = 0; i < points.length; i++) {
      var label = String((points[i] && points[i][14]) || '').trim();
      if (!label) continue;
      total++;
      counts[label] = (counts[label] || 0) + 1;
    }
    if (!total) return '';
    for (var key in counts) if (counts[key] > bestN) { best = key; bestN = counts[key]; }
    if (minShare && bestN / total < minShare) return '';
    return best;
  }

  function dominantPlaceLabelForMarkers(markers, minShare) {
    var pts = [];
    for (var i = 0; i < markers.length; i++) {
      if (markers[i] && markers[i]._photo) pts.push(markers[i]._photo);
    }
    return dominantPlaceLabel(pts, minShare);
  }

  function clusterIcon(cluster) {
    var count = cluster.getChildCount();
    var size, font;
    // On the world-wide "All years" overview the bubbles would crowd each
    // other, so use a more compact scale there.
    var compact = state.year === 'all' && map.getZoom() <= 3.25;
    if (compact) {
      if (count < 10) { size = 29; font = 11.5; }
      else if (count < 100) { size = 35; font = 12; }
      else if (count < 500) { size = 42; font = 12.5; }
      else if (count < 2000) { size = 48; font = 13; }
      else { size = 55; font = 13; }
    } else if (count < 10) { size = 38; font = 13; }
    else if (count < 100) { size = 46; font = 13.5; }
    else if (count < 500) { size = 55; font = 14; }
    else if (count < 2000) { size = 64; font = 14; }
    else { size = 74; font = 15; }
    var label;
    if (count >= 1000) label = (count / 1000).toFixed(count >= 9950 ? 0 : 1).replace(/\.0$/, '') + 'k';
    else label = nf.format(count);
    return L.divIcon({
      html: '<div class="cluster-bubble" style="font-size:' + font + 'px">' + label + '</div>',
      className: 'travel-cluster',
      iconSize: L.point(size, size)
    });
  }
  pinsLayer.options.iconCreateFunction = clusterIcon;

  /* ---------------- Always-visible place labels ----------------
     One short label per concrete place, independent of how many photos are
     clustered there and independent of zoom. Collision avoidance keeps the
     overview readable; the layer can be switched off from the sidebar. */
  var placeLabelLayer = L.layerGroup().addTo(map);
  var placeLabelCache = { key: null, groups: [] };
  var placeLabelTimer = null;

  function placeGroupsForView(view) {
    var key = state.year + '|' + (state.albumKey || '');
    if (placeLabelCache.key === key) return placeLabelCache.groups;
    var pts = visiblePoints(view);
    var groups = {};
    for (var i = 0; i < pts.length; i++) {
      var p = pts[i];
      var label = p[14] || '';
      if (!label) continue;
      var g = groups[label];
      if (!g) g = groups[label] = { label: label, count: 0, lat: 0, lon: 0 };
      g.count++;
      g.lat += p[0];
      g.lon += p[1];
    }
    var out = [];
    for (var name in groups) {
      var item = groups[name];
      item.lat /= item.count;
      item.lon /= item.count;
      out.push(item);
    }
    out.sort(function (a, b) {
      return b.count - a.count || a.label.localeCompare(b.label);
    });
    placeLabelCache = { key: key, groups: out };
    return out;
  }

  function renderPlaceLabels(view) {
    placeLabelLayer.clearLayers();
    if (!state.labels) return;
    if (!map._loaded) return;
    // On the whole-world view labels would only clutter the overview.
    if (map.getZoom() < 4) return;
    var groups = placeGroupsForView(view);
    if (!groups.length) return;
    var zoom = map.getZoom();
    var baseOffset = zoom <= 4 ? 42 : 22;
    var offsets = [baseOffset];
    if (zoom >= 6) offsets.push(baseOffset + 18, baseOffset + 36);
    var bounds = map.getBounds().pad(0.06);
    var placed = [];
    var shown = 0;
    for (var i = 0; i < groups.length; i++) {
      var g = groups[i];
      if (!bounds.contains([g.lat, g.lon])) continue;
      var pt = map.latLngToContainerPoint([g.lat, g.lon]);
      var width = Math.min(210, Math.max(38, g.label.length * 6.4 + 16));
      var height = 18;
      var x = pt.x - width / 2;
      var rect = null, chosenOffset = 0;
      for (var k = 0; k < offsets.length; k++) {
        var offset = offsets[k];
        var candidate = [x - 3, pt.y + offset - 3, x + width + 3, pt.y + offset + height + 3];
        var overlaps = false;
        for (var j = 0; j < placed.length; j++) {
          var r = placed[j];
          if (candidate[0] < r[2] && candidate[2] > r[0] && candidate[1] < r[3] && candidate[3] > r[1]) {
            overlaps = true;
            break;
          }
        }
        if (!overlaps) {
          rect = candidate;
          chosenOffset = offset;
          break;
        }
      }
      if (!rect) continue;
      placed.push(rect);
      var tag = '<div class="place-tag" style="top:' + chosenOffset + 'px">' + escapeHtml(g.label) + '</div>';
      placeLabelLayer.addLayer(L.marker([g.lat, g.lon], {
        pane: 'placeLabelPane',
        interactive: false,
        keyboard: false,
        icon: L.divIcon({
          className: 'place-label-wrap',
          html: tag,
          iconSize: L.point(0, 0),
          iconAnchor: L.point(0, 0)
        })
      }));
      shown++;
      if (shown >= 350) break;
    }
  }

  function schedulePlaceLabels() {
    if (placeLabelTimer) clearTimeout(placeLabelTimer);
    placeLabelTimer = setTimeout(function () {
      placeLabelTimer = null;
      renderPlaceLabels(activeView());
    }, 60);
  }

  var PLAY_SVG = '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="M8.2 5.5v13l10.6-6.5z" fill="currentColor"/></svg>';

  function routeBearing(a, b) {
    var lat1 = a[0] * Math.PI / 180, lat2 = b[0] * Math.PI / 180;
    var dLon = (b[1] - a[1]) * Math.PI / 180;
    var y = Math.sin(dLon) * Math.cos(lat2);
    var x = Math.cos(lat1) * Math.sin(lat2) - Math.sin(lat1) * Math.cos(lat2) * Math.cos(dLon);
    return (Math.atan2(y, x) * 180 / Math.PI + 360) % 360;
  }

  function routeArrowIcon(bearing, derived, daily) {
    return L.divIcon({
      className: 'route-arrow-wrap',
      html: '<div class="route-arrow' + (derived ? ' is-derived' : '') + (daily ? ' is-daily' : '') + '"><svg viewBox="0 0 24 24" width="14" height="14" style="transform:rotate(' + bearing.toFixed(1) + 'deg)" aria-hidden="true"><path d="M12 2 19 20 12 16 5 20z" fill="currentColor"/></svg></div>',
      iconSize: [16, 16], iconAnchor: [8, 8]
    });
  }

  function renderRoutes(view) {
    routeLayer.clearLayers();
    var album = activeAlbum(view);
    if (!album) return;
    var routes = album.routes && album.routes.length ? album.routes : null;
    var derived = false;
    var daily = false;
    if (!routes && album.photo_routes && album.photo_routes.length) {
      routes = album.photo_routes;
      derived = true;
    } else if (!routes && album.daily_routes && album.daily_routes.length) {
      routes = album.daily_routes;
      derived = true;
      daily = true;
    }
    if (!routes) return;
    routes.forEach(function (route) {
      (route.segments || []).forEach(function (segment) {
        var pts = segment.points || [];
        if (pts.length < 2) return;
        var latlngs = pts.map(function (p) { return [p[0], p[1]]; });
        var line = L.polyline(latlngs, {
          pane: 'routePane',
          color: daily ? '#0f766e' : (derived ? '#7c3aed' : '#ea580c'),
          weight: daily ? 2.2 : (derived ? 2.5 : 3),
          opacity: daily ? 0.55 : (derived ? 0.55 : 0.78),
          dashArray: daily ? '2 7' : (derived ? '7 6' : null),
          lineCap: 'round', lineJoin: 'round'
        });
        if (route.name) line.bindTooltip(route.name, { sticky: true });
        routeLayer.addLayer(line);
        var step = Math.max(1, Math.ceil(pts.length / 10));
        for (var i = step; i < pts.length; i += step) {
          routeLayer.addLayer(L.marker([pts[i][0], pts[i][1]], {
            pane: 'routeArrowPane',
            icon: routeArrowIcon(routeBearing(pts[i - 1], pts[i]), derived, daily),
            interactive: false, keyboard: false
          }));
        }
      });
    });
  }

  function renderMapContent(view, rebuildMarkers) {
    var pts = visiblePoints(view);
    if (state.heat) {
      if (!map.hasLayer(heatLayer)) heatLayer.addTo(map);
      heatLayer.setLatLngs(pts.map(function (p) { return [p[0], p[1], 1.0]; }));
    } else if (map.hasLayer(heatLayer)) {
      map.removeLayer(heatLayer);
    }

    if (rebuildMarkers) {
      pinsLayer.clearLayers();
      var markers = [];
      for (var i = 0; i < pts.length; i++) {
        var p = pts[i];
        var albumName = pointAlbumNames(view, p);
        var approximate = !!p[8];
        var m = L.marker([p[0], p[1]], {
          icon: approximate ? approximateIcon : (p[4] === 1 ? videoIcon : photoIcon),
          keyboard: false,
          title: (approximate ? '≈ Approximate location only (no GPS): ' + (p[14] || 'folder-name clue') +
                   ' · ±' + p[9] + ' km · ' + (p[11] || 'uncertain') + ' · ' : (p[14] ? p[14] + ' · ' : '')) +
                 (p[2] ? fmtFullDate(p[2]) : 'Date unknown') + ' · ' + albumName
        });
        m._photo = p;
        m.on('click', (function (pt) {
          return function () { showSinglePhoto(pt); };
        })(p));
        markers.push(m);
      }
      pinsLayer.addLayers(markers);
    }
    if (state.pins) {
      if (!map.hasLayer(pinsLayer)) pinsLayer.addTo(map);
    } else if (map.hasLayer(pinsLayer)) {
      map.removeLayer(pinsLayer);
    }
    renderRoutes(view);
    renderPlaceLabels(view);
  }

  function fitView(view, animate) {
    var opts = { padding: [50, 50], maxZoom: 10, animate: !!animate, duration: 0.8 };
    if (map.hasLayer(pinsLayer)) pinsLayer.closePopup && pinsLayer.closePopup();
    map.closePopup();
    if (animate) map.flyToBounds(view.bounds, { padding: opts.padding, maxZoom: opts.maxZoom, duration: opts.duration });
    else map.fitBounds(view.bounds, { padding: opts.padding, maxZoom: opts.maxZoom, animate: false });
  }

  function focusAlbum(album) {
    map.closePopup();
    var b = album.bounds;
    var dLat = b[1][0] - b[0][0], dLon = b[1][1] - b[0][1];
    if (Math.max(dLat, dLon) < 0.0005) {
      map.flyTo(album.center, 13, { duration: 0.85 });
    } else {
      map.flyToBounds(b, { padding: [70, 70], maxZoom: 12, duration: 0.85 });
    }
  }

  /* ---------------- Photos at a place: direct links to the source files ----------------
     Point layout: [lat, lon, date, albumIndex, isVideo, originalFileUrl, previewJpegUrl].
     Gallery tiles and the large viewer use small, browser-safe JPEG previews
     generated locally from the originals (so HEIC/DNG and large photos always
     display). The original file URL is kept as a virtual link; originals are
     never modified or moved. */
  var GALLERY_BATCH = 24;
  var gallery = { view: null, points: [], rendered: 0, panelOpen: false };
  var lb = { open: false, index: -1, token: 0, points: [], view: null };

  function photoDateSpan(points) {
    var first = null, last = null;
    for (var i = 0; i < points.length; i++) {
      var d = points[i][2];
      if (!d) continue;
      if (first === null || d < first) first = d;
      if (last === null || d > last) last = d;
    }
    if (!first) return '';
    if (first === last) return fmtFullDate(first);
    var a = parts(first), b = parts(last);
    if (a && b && a.y === b.y) return fmtRange(first, last);
    if (a && b) return fmtShort(first) + ' ' + a.y + ' – ' + fmtShort(last) + ' ' + b.y;
    return '';
  }

  function renderNextBatch() {
    if (!gallery.points.length) return;
    var grid = $('photo-grid');
    var frag = document.createDocumentFragment();
    var end = Math.min(gallery.rendered + GALLERY_BATCH, gallery.points.length);
    for (var i = gallery.rendered; i < end; i++) {
      var p = gallery.points[i];
      var albumName = pointAlbumNames(gallery.view, p);
      var tile = document.createElement('button');
      tile.type = 'button';
      tile.className = 'photo-tile' + (p[4] === 1 ? ' is-video' : '');
      tile.setAttribute('role', 'listitem');
      tile.title = (p[2] ? fmtFullDate(p[2]) : 'Date unknown') + ' · ' + albumName;
      tile.setAttribute('aria-label', (p[4] === 1 ? 'Open video from ' : 'Open photo from ') + fmtFullDate(p[2]) + ', ' + albumName);
      if (p[4] === 1) {
        tile.innerHTML = '<span class="tile-play"><span>' + PLAY_SVG + '</span>Video</span>';
        if (!p[5]) tile.classList.add('is-missing');
      } else if (p[6]) {
        var img = document.createElement('img');
        img.loading = 'lazy';
        img.decoding = 'async';
        img.draggable = false;
        img.alt = '';
        img.src = previewUrl(p);
        img.addEventListener('error', function (ev) {
          var parent = ev.currentTarget.parentNode;
          if (parent) parent.classList.add('is-missing');
          ev.currentTarget.remove();
        });
        tile.appendChild(img);
      } else {
        tile.classList.add('is-missing');
      }
      if (p[2] && p[4] !== 1) {
        var dateTag = document.createElement('span');
        dateTag.className = 'tile-date';
        dateTag.textContent = fmtShort(p[2]);
        tile.appendChild(dateTag);
      }
      tile.addEventListener('click', (function (index) {
        return function () { openLightbox(index); };
      })(i));
      frag.appendChild(tile);
    }
    grid.appendChild(frag);
    gallery.rendered = end;
    var remaining = gallery.points.length - end;
    var moreWrap = $('photo-more-wrap');
    moreWrap.hidden = remaining <= 0;
    if (remaining > 0) {
      var take = Math.min(GALLERY_BATCH, remaining);
      $('photo-more').textContent = 'Show ' + nf.format(take) + ' more ' + (take === 1 ? 'photo' : 'photos') + ' (' + nf.format(remaining) + ' remaining)';
    }
  }

  function showGallery(view, points, opts) {
    gallery.view = view;
    gallery.points = points.slice().sort(function (a, b) {
      return (a[2] || '9999').localeCompare(b[2] || '9999');
    });
    gallery.rendered = 0;
    $('panel-kicker').textContent = opts.kicker || 'Place';
    $('panel-title').textContent = opts.title || 'Photos';
    $('panel-sub').textContent = opts.sub || '';
    $('panel-back').hidden = !state.albumKey;
    $('photo-grid').innerHTML = '';
    $('photo-more-wrap').hidden = true;
    $('photo-scroll').scrollTop = 0;
    var open = gallery.points.length > 0;
    $('photo-scroll').hidden = !open;
    $('panel-empty').hidden = open;
    if (!open) {
      $('panel-empty-title').textContent = 'No original photo link available';
      $('panel-empty-text').textContent = 'This item has no linked source file in the scan.';
    }
    var panel = $('photo-panel');
    panel.classList.add('is-open');
    panel.setAttribute('aria-hidden', 'false');
    gallery.panelOpen = true;
    if (open) renderNextBatch();
  }

  function closeGallery() {
    if (lb.open) closeLightbox();
    gallery.panelOpen = false;
    gallery.points = [];
    gallery.rendered = 0;
    gallery.view = null;
    $('photo-grid').innerHTML = '';
    $('photo-more-wrap').hidden = true;
    var panel = $('photo-panel');
    panel.classList.remove('is-open');
    panel.setAttribute('aria-hidden', 'true');
    $('panel-back').hidden = true;
  }

  function showSinglePhoto(point) {
    var view = activeView();
    showGallery(view, [point], {
      kicker: point[4] === 1 ? 'Original video' : 'Original photo',
      title: pointAlbumNames(view, point),
      sub: (point[2] ? fmtFullDate(point[2]) : 'Date unknown') + ' · ' + pointYears(view, point) +
           (point[8] ? ' · ≈ approximate location from folder name — not GPS · ±' + point[9] + ' km · ' + (point[11] || 'uncertain') : '') +
           (!point[8] && point[14] ? ' · ' + point[14] : '')
    });
    openLightbox(0);
  }

  function showClusterPhotos(markers) {
    var view = activeView();
    var pts = [];
    for (var i = 0; i < markers.length; i++) if (markers[i]._photo) pts.push(markers[i]._photo);
    if (!pts.length) return;
    var albumIds = {};
    for (var j = 0; j < pts.length; j++) {
      pointAlbumIndices(pts[j]).forEach(function (i) { albumIds[i] = true; });
    }
    var ids = Object.keys(albumIds);
    var singleAlbum = ids.length === 1 ? view.albums[Number(ids[0])] : null;
    var span = photoDateSpan(pts);
    var placeTitle = dominantPlaceLabel(pts, 0.5);
    showGallery(view, pts, {
      kicker: singleAlbum ? 'Place · ' + (pts.length === 1 ? '1 photo' : nf.format(pts.length) + ' photos') : 'Place · ' + ids.length + ' albums',
      title: placeTitle || (singleAlbum ? singleAlbum.display : 'Photos at this place'),
      sub: nf.format(pts.length) + (pts.length === 1 ? ' photo' : ' photos') + (span ? ' · ' + span : '') +
           (placeTitle && singleAlbum ? ' · ' + singleAlbum.display : '')
    });
  }

  function showAlbumPhotos(album) {
    var view = activeView();
    showGallery(view, visiblePoints(view), {
      kicker: 'Trip & album',
      title: album.display,
      sub: albumMeta(album) + (state.year === 'all' ? ' · ' + album.year : '')
    });
  }

  /* ---------------- Lightbox: the large view loads the untouched original ---------------- */
  function openLightbox(index) {
    if (!gallery.points.length || index < 0 || index >= gallery.points.length) return;
    lb.open = true;
    lb.index = index;
    lb.points = gallery.points;
    lb.view = gallery.view;
    var box = $('lightbox');
    box.classList.add('is-open');
    box.setAttribute('aria-hidden', 'false');
    showLightboxItem();
  }

  function showLightboxItem() {
    if (!lb.open) return;
    var token = ++lb.token;
    var p = lb.points[lb.index];
    var albumName = pointAlbumNames(lb.view, p);
    var isVideo = p[4] === 1;
    var img = $('lb-img'), vid = $('lb-video'), status = $('lb-status'), statusText = $('lb-status-text'), spinner = $('lb-spinner');
    var prev = $('lb-prev'), next = $('lb-next');
    var multiple = lb.points.length > 1;
    prev.hidden = !multiple;
    next.hidden = !multiple;
    prev.disabled = lb.index === 0;
    next.disabled = lb.index === lb.points.length - 1;
    $('lb-counter').hidden = !multiple;
    $('lb-counter').textContent = nf.format(lb.index + 1) + ' / ' + nf.format(lb.points.length);
    $('lb-caption-text').textContent = (p[2] ? fmtFullDate(p[2]) : 'Date unknown') + ' · ' + albumName + (isVideo ? ' · Video' : '');
    var origLink = $('lb-original');
    if (p[5] && !DATA.disable_originals && !REMOTE_VIEW) {
      origLink.href = p[7] ? originalUrl(p) : p[5];
      origLink.hidden = false;
    } else {
      origLink.hidden = true;
      origLink.removeAttribute('href');
    }

    img.classList.remove('is-visible');
    img.hidden = true;
    img.onload = img.onerror = null;
    img.removeAttribute('src');
    vid.pause();
    vid.hidden = true;
    vid.onloadeddata = vid.onerror = null;
    vid.removeAttribute('src');
    try { vid.load(); } catch (ignore) {}
    status.classList.remove('is-hidden');
    spinner.hidden = false;

    if (!isVideo && !p[6]) {
      statusText.textContent = 'No browser preview is available for this photo yet.';
      spinner.hidden = true;
      return;
    }

    if (isVideo) {
      var videoSrc = '';
      if (p[6]) {
        // Browser-playable MP4 proxy for AVI/MTS/3GP and other legacy formats.
        videoSrc = previewUrl(p);
      } else if (DATA.disable_originals || REMOTE_VIEW) {
        statusText.textContent = 'Videos sind in der LAN-/Android-Ansicht nicht verfügbar. Bitte auf dem Mac öffnen.';
        spinner.hidden = true;
        return;
      } else if (!p[5]) {
        statusText.textContent = 'No original video link is stored for this item.';
        spinner.hidden = true;
        return;
      } else {
        videoSrc = (p[7] && DATA.original_prefix != null) ? ((DATA.original_prefix || '') + p[7]) : p[5];
      }
      statusText.textContent = 'Loading original video…';
      vid.hidden = false;
      vid.onloadeddata = function () {
        if (token !== lb.token) return;
        status.classList.add('is-hidden');
      };
      vid.onerror = function () {
        if (token !== lb.token) return;
        statusText.textContent = p[6]
          ? 'This video could not be played in the browser. Open the original in VLC.'
          : 'This video could not be opened in the browser.';
        spinner.hidden = true;
      };
      vid.src = videoSrc;
      try { vid.load(); } catch (ignore2) {}
    } else {
      statusText.textContent = 'Loading preview…';
      img.hidden = false;
      img.alt = (p[2] ? fmtFullDate(p[2]) : 'Photo') + ' · ' + albumName;
      img.onload = function () {
        if (token !== lb.token) return;
        img.classList.add('is-visible');
        status.classList.add('is-hidden');
      };
      img.onerror = function () {
        if (token !== lb.token) return;
        img.hidden = true;
        statusText.textContent = 'The preview image could not be loaded (preview file missing or moved).';
        spinner.hidden = true;
      };
      img.src = previewUrl(p);
      if (img.complete && img.naturalWidth > 0) {
        img.classList.add('is-visible');
        status.classList.add('is-hidden');
      }
    }
  }

  function stepLightbox(delta) {
    if (!lb.open) return;
    var target = lb.index + delta;
    if (target < 0 || target >= lb.points.length) return;
    lb.index = target;
    showLightboxItem();
  }

  function closeLightbox() {
    if (!lb.open) return;
    lb.open = false;
    lb.token++;
    lb.points = [];
    lb.view = null;
    var box = $('lightbox');
    box.classList.remove('is-open');
    box.setAttribute('aria-hidden', 'true');
    var img = $('lb-img'), vid = $('lb-video');
    img.classList.remove('is-visible');
    img.onload = img.onerror = null;
    img.removeAttribute('src');
    img.hidden = true;
    vid.onloadeddata = vid.onerror = null;
    vid.pause();
    vid.removeAttribute('src');
    try { vid.load(); } catch (ignore) {}
    vid.hidden = true;
  }

  function bindGalleryControls() {
    $('panel-close').addEventListener('click', closeGallery);
    $('photo-more').addEventListener('click', renderNextBatch);
    $('lb-close').addEventListener('click', closeLightbox);
    $('lb-prev').addEventListener('click', function () { stepLightbox(-1); });
    $('lb-next').addEventListener('click', function () { stepLightbox(1); });
    var swipeX = null, swipeY = null, lastSwipe = 0;
    $('lb-stage').addEventListener('touchstart', function (ev) {
      if (ev.touches.length !== 1) { swipeX = null; return; }
      swipeX = ev.touches[0].clientX; swipeY = ev.touches[0].clientY;
    }, { passive: true });
    $('lb-stage').addEventListener('touchend', function (ev) {
      if (swipeX === null || !ev.changedTouches.length) return;
      var dx = ev.changedTouches[0].clientX - swipeX;
      var dy = ev.changedTouches[0].clientY - swipeY;
      swipeX = null;
      if (Math.abs(dx) > 55 && Math.abs(dx) > Math.abs(dy) * 1.4) {
        lastSwipe = Date.now();
        stepLightbox(dx < 0 ? 1 : -1);
      }
    }, { passive: true });
    $('lb-stage').addEventListener('click', function (ev) {
      if (Date.now() - lastSwipe < 450) return;
      if (ev.target === this) closeLightbox();
    });
    pinsLayer.on('clusterclick', function (ev) {
      if (ev.layer && ev.layer.getAllChildMarkers) showClusterPhotos(ev.layer.getAllChildMarkers());
    });
    document.addEventListener('keydown', function (ev) {
      if (!lb.open && !gallery.panelOpen) return;
      if (ev.key === 'Escape') {
        if (lb.open) closeLightbox();
        else if (gallery.panelOpen) closeGallery();
      } else if (lb.open && ev.key === 'ArrowLeft') {
        ev.preventDefault();
        stepLightbox(-1);
      } else if (lb.open && ev.key === 'ArrowRight') {
        ev.preventDefault();
        stepLightbox(1);
      }
    });
  }

  /* ---------------- UI rendering ---------------- */
  function renderYearPills() {
    if (SINGLE) {
      // A per-year page contains only that year and has no year switcher.
      var yearSection = document.querySelector('.year-section');
      if (yearSection) yearSection.style.display = 'none';
      var tagline = document.querySelector('.tagline');
      if (tagline) tagline.textContent = 'Your ' + state.year + ' travel map.';
      document.title = state.year + ' · Places I\u2019ve been';
      return;
    }
    var wrap = $('year-list');
    wrap.innerHTML = '';
    var entries = [{ key: 'all', label: 'All', count: ALL.count, title: 'All years' }];
    YEAR_KEYS.forEach(function (y) {
      entries.push({ key: String(y), label: String(y), count: DATA.years[String(y)].count, title: String(y) });
    });
    entries.forEach(function (e) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'year-pill' + (state.year === e.key ? ' is-active' : '');
      b.setAttribute('role', 'tab');
      b.setAttribute('aria-selected', state.year === e.key ? 'true' : 'false');
      b.setAttribute('aria-label', e.title + ': ' + nf.format(e.count) + ' photos');
      b.title = e.title + ' · ' + nf.format(e.count) + ' photos';
      b.dataset.year = e.key;
      b.innerHTML = '<span>' + e.label + '</span><small>' + nf.format(e.count) + '</small>';
      b.addEventListener('click', function () { selectYear(e.key, true); });
      wrap.appendChild(b);
    });
    $('year-note').textContent = DATA.summary.first_year + ' – ' + DATA.summary.last_year + ' · ' + nf.format(ALL.count) + ' photos';
  }

  function updateYearPills() {
    var btns = $('year-list').children;
    for (var i = 0; i < btns.length; i++) {
      var on = btns[i].dataset.year === state.year;
      btns[i].classList.toggle('is-active', on);
      btns[i].setAttribute('aria-selected', on ? 'true' : 'false');
    }
  }

  function renderStats(view) {
    $('stat-photos').textContent = nf.format(view.count);
    $('stat-days').textContent = nf.format(view.days);
    $('stat-albums').textContent = nf.format(view.albums.length);
  }

  function albumMeta(a) {
    var unit = a.count === 1 ? 'photo' : 'photos';
    var base = nf.format(a.count) + ' ' + unit;
    if (!a.first) return base;
    return base + ' · ' + fmtRange(a.first, a.last || a.first);
  }

  function renderAlbums(view) {
    var list = $('album-list');
    var keepScroll = list.scrollTop;
    list.innerHTML = '';
    $('album-count').textContent = view.albums.length;
    $('all-albums-btn').hidden = !state.albumKey;
    var frag = document.createDocumentFragment();
    view.albums.forEach(function (a) {
      var b = document.createElement('button');
      b.type = 'button';
      var on = state.albumKey === a.key;
      b.className = 'album-item' + (on ? ' is-active' : '');
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      b.dataset.key = a.key;
      b.title = a.name;
      var dot = document.createElement('span');
      dot.className = 'album-dot';
      dot.style.setProperty('--hue', String(a.hue));
      var txt = document.createElement('span');
      txt.className = 'album-text';
      var title = document.createElement('span');
      title.className = 'album-title';
      title.textContent = a.display;
      var sub = document.createElement('span');
      sub.className = 'album-sub';
      sub.textContent = albumMeta(a);
      txt.appendChild(title); txt.appendChild(sub);
      b.appendChild(dot); b.appendChild(txt);
      if (a.routes && a.routes.length) {
        var routeChip = document.createElement('span');
        routeChip.className = 'album-route-chip';
        routeChip.textContent = 'GPX';
        routeChip.title = 'This trip has a GPX route';
        b.appendChild(routeChip);
      } else if (a.photo_routes && a.photo_routes.length) {
        var gpsChip = document.createElement('span');
        gpsChip.className = 'album-route-chip is-derived';
        gpsChip.textContent = 'GPS';
        gpsChip.title = 'Photo positions ordered by capture time';
        b.appendChild(gpsChip);
      } else if (a.daily_routes && a.daily_routes.length) {
        var dailyChip = document.createElement('span');
        dailyChip.className = 'album-route-chip is-daily';
        dailyChip.textContent = '≈';
        dailyChip.title = 'Approximate locations ordered by day';
        b.appendChild(dailyChip);
      }
      if (state.year === 'all') {
        var chip = document.createElement('span');
        chip.className = 'album-year-chip';
        chip.textContent = a.year;
        b.appendChild(chip);
      }
      var arrow = document.createElement('span');
      arrow.className = 'album-arrow';
      arrow.innerHTML = '<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="M6 3.3 10.7 8 6 12.7" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>';
      b.appendChild(arrow);
      b.addEventListener('click', function () { toggleAlbum(a.key); });
      frag.appendChild(b);
    });
    list.appendChild(frag);
    list.scrollTop = keepScroll;
  }

  function updateBadge(view) {
    var a = activeAlbum(view);
    $('badge-main').textContent = state.year === 'all' ? 'All years' : state.year;
    if (a) {
      $('badge-detail').textContent = a.display + ' · ' + nf.format(a.count) + (a.count === 1 ? ' photo' : ' photos');
    } else {
      $('badge-detail').textContent = nf.format(view.count) + ' photos · ' + nf.format(view.days) + ' days · ' + view.albums.length + ' albums';
    }
  }

  function syncLayerControls() {
    var heatBtn = $('toggle-heat'), pinBtn = $('toggle-pins'), labelBtn = $('toggle-labels');
    heatBtn.classList.toggle('is-on', state.heat);
    heatBtn.setAttribute('aria-pressed', state.heat ? 'true' : 'false');
    pinBtn.classList.toggle('is-on', state.pins);
    pinBtn.setAttribute('aria-pressed', state.pins ? 'true' : 'false');
    if (labelBtn) {
      labelBtn.classList.toggle('is-on', state.labels);
      labelBtn.setAttribute('aria-pressed', state.labels ? 'true' : 'false');
    }
    $('heat-legend').classList.toggle('is-hidden', !state.heat);
  }

  function selectYear(year, animate) {
    closeGallery();
    state.year = year;
    state.albumKey = null;
    var view = activeView();
    updateYearPills();
    renderStats(view);
    renderAlbums(view);
    $('album-list').scrollTop = 0;
    updateBadge(view);
    renderMapContent(view, true);
    fitView(view, animate);
  }

  function toggleAlbum(key) {
    var view = activeView();
    var scroll = $('album-list').scrollTop;
    if (state.albumKey === key) {
      state.albumKey = null;
      closeGallery();
    } else {
      state.albumKey = key;
    }
    renderAlbums(view);
    $('album-list').scrollTop = scroll;
    updateBadge(view);
    renderMapContent(view, true);
    var a = activeAlbum(view);
    if (a) {
      focusAlbum(a);
      showAlbumPhotos(a);
    }
    else fitView(view, true);
  }

  function showAllAlbums() {
    var view = activeView();
    closeGallery();
    state.albumKey = null;
    renderAlbums(view);
    updateBadge(view);
    renderMapContent(view, true);
    fitView(view, true);
  }

  function bindControls() {
    $('toggle-heat').addEventListener('click', function () {
      state.heat = !state.heat;
      var view = activeView();
      syncLayerControls();
      if (state.heat) {
        if (!map.hasLayer(heatLayer)) heatLayer.addTo(map);
        heatLayer.setLatLngs(visiblePoints(view).map(function (p) { return [p[0], p[1], 1.0]; }));
      } else if (map.hasLayer(heatLayer)) {
        map.removeLayer(heatLayer);
      }
    });
    $('toggle-pins').addEventListener('click', function () {
      state.pins = !state.pins;
      syncLayerControls();
      if (state.pins) pinsLayer.addTo(map);
      else if (map.hasLayer(pinsLayer)) map.removeLayer(pinsLayer);
    });
    $('toggle-labels').addEventListener('click', function () {
      state.labels = !state.labels;
      syncLayerControls();
      renderPlaceLabels(activeView());
    });
    var baseBtns = document.querySelectorAll('.base-btn');
    for (var i = 0; i < baseBtns.length; i++) {
      baseBtns[i].addEventListener('click', function (ev) {
        var name = ev.currentTarget.dataset.base;
        if (name === state.base) return;
        state.base = name;
        applyTheme(name);
        for (var j = 0; j < baseBtns.length; j++) {
          var on = baseBtns[j].dataset.base === name;
          baseBtns[j].classList.toggle('is-active', on);
          baseBtns[j].setAttribute('aria-pressed', on ? 'true' : 'false');
        }
      });
    }
    $('reset-view').addEventListener('click', showAllAlbums);
    $('all-albums-btn').addEventListener('click', showAllAlbums);
    $('panel-back').addEventListener('click', showAllAlbums);
    bindGalleryControls();
  }

  // Live mode (Mac-LAN server): poll the lightweight version endpoint and
  // reload automatically when update_maps has produced a newer map.
  function initLiveReload() {
    if (!/^https?:$/.test(location.protocol) || typeof window.fetch !== 'function') return;
    var currentVersion = null;
    function check() {
      window.fetch('/api/version', { cache: 'no-store' })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (v) {
          if (!v || !v.version) return;
          if (currentVersion === null) { currentVersion = v.version; return; }
          if (v.version !== currentVersion) window.location.reload();
        }).catch(function () {});
    }
    check();
    window.setInterval(function () { if (!document.hidden) check(); }, 30000);
    document.addEventListener('visibilitychange', function () { if (!document.hidden) check(); });
  }
  initLiveReload();

  /* ---------------- start ---------------- */
  bindControls();
  syncLayerControls();
  renderYearPills();
  selectYear(state.year, false);
  updateOfflineLabels();
  // Let the browser paint the loading state, then reveal the finished map.
  requestAnimationFrame(function () {
    setTimeout(function () { $('loading').classList.add('is-hidden'); }, 60);
  });
})();
