# Photo Atlas (generischer Workflow-Klon)

Lokale Foto-Reisekarte mit sicherem Festplatten-Backup. Dieses Projekt ist eine
generische Adaption des bestehenden Reisekarten-Workflows: gleiche Pipeline,
gleiche Karten-UI, aber **ohne persönliche Pfade, Namen oder Sonderregeln**.
Alle Ausschlüsse, Schreibweisen und Spiegel-Bereiche kommen aus einer
Konfigurationsdatei.

## Pipeline

1. **Snapshot** — friert die sichtbare Medienliste ein (Pfad, Größe, mtime,
   Online-only-Flag). Fotos werden nicht kopiert.
2. **Scan** — liest Datum/GPS aus EXIF (Pillow), macOS-Metadaten oder ExifTool.
   Fotos ohne GPS werden konservativ über GPS-Nachbarn im selben Ordner bzw.
   konfigurierte Orts-Aliase verortet; Ergebnisse bleiben als „approximate“
   markiert.
3. **Previews** — erzeugt kleine JPEG-Vorschauen. Originale werden nie
   verändert.
4. **Build** — baut eigenständige Offline-Karten (Leaflet + eingebettete
   Vektorbasemap) pro Jahr und eine Jahresübersicht.
5. **Sync** — optionaler Abgleich zu einem Backup-Ziel: Dry-Run-Plan, dann
   Apply. Standardmäßig additiv; Löschen nur in Pfaden, die explizit in
   `backup.mirror_globs` stehen.

## Konfiguration

`config.example.json` kopieren und anpassen:

```bash
cp config.example.json config.json
```

Wichtige Felder:

- `photos_root`: Wurzel der Fotosammlung.
- `library_dir`: Ausgabeordner für `data/`, `previews/`, `site/` und HTML.
  Darf außerhalb oder innerhalb von `photos_root` liegen; der Ordner wird
  automatisch von Scan und Sync ausgeschlossen.
- `filters.top_level_allow_globs`: welche obersten Ordner die Karte nutzt
  (z. B. `["20??", "Trips"]`). Standard `["*"]`.
- `filters.exclude_globs`: privacy-/projektbezogene Ausschlüsse als Globs,
  z. B. `["**/Private/**", "**/Scans/**"]`. Leer lassen für keine.
- `filters.exclude_dir_names`: zusätzliche Ordnernamen (exakt/Glob).
- `filters.skip_screenshots`: Screenshots standardmäßig von der Karte
  ausschließen.
- `places.ignore_names`: Personennamen, die nie als Ortsname gelten.
- `places.manual`: manuelle Orte inkl. Koordinaten und Aliasen.
- `places.max_anchor_radius_km`: maximale Streuung, ab der ein GPS-Anker
  verworfen wird.
- `backup.target_root`: Zielplatte bzw. Zielordner.
- `backup.mirror_globs`: **einzige** Bereiche, in denen das Ziel exakt
  gespiegelt wird (Löschen von Ziel-Dateien/Ordnern, die an der Quelle fehlen).
  Beispiele: `["2025/20250701-Norway/**"]` oder `["**/Trip-Iceland/**"]`.
  Leer = nirgends löschen.
- `backup.exclude_globs`: zusätzliche Sync-Ausschlüsse.
- `previews.fallback_roots`, `video.fallback_roots`: alternative Quellen (z. B.
  eine lokale Festplatte), wenn die Mac-Datei online-only/missing ist.

## Befehle

Mit Python 3.9+ und Pillow (empfohlen; `pip install -r requirements.txt`):

```bash
# Einzelschritte
python -m fotoatlas -c config.json snapshot
python -m fotoatlas -c config.json scan
python -m fotoatlas -c config.json previews
python -m fotoatlas -c config.json video-proxies
python -m fotoatlas -c config.json build

# Alles in einem
python -m fotoatlas -c config.json update --workers 2

# Sichere Synchronisation: erst Plan, dann anwenden
python -m fotoatlas -c config.json sync
python -m fotoatlas -c config.json sync --apply /path/to/backup_plan_YYYYMMDD-HHMMSS.json
```

`update` erzeugt `library_dir/index.html`, `all-years.html`, `site/index.html`
und `by-year/<Jahr>.html`. Die Karten funktionieren per `file://` und offline.

### Optional: ungefähre GPS-Daten in die Fotos schreiben

Nur nach ausdrücklicher Prüfung des Plans:

```bash
python -m fotoatlas -c config.json write-approx-gps            # Dry-Run
python -m fotoatlas -c config.json write-approx-gps --apply    # schreibt EXIF
```

ExifTool überschreibt dabei nur Fotos ohne vorhandene GPS-Tags und markiert die
Werte als „approximate“. Ohne `--apply` wird nichts geschrieben.

## Sync-Sicherheit

- Die Quelle (Mac) wird nie verändert.
- Standard: keine Löschungen, weil `mirror_globs` leer ist.
- Dateien nur im Ziel, die an der Quelle fehlen, bleiben erhalten.
- Innerhalb der Spiegel-Globs werden überschüssige Dateien/Ordner gelöscht.
- Geänderte Dateien am selben Pfad werden vorher unter
  `_smartsync_conflicts/<stamp>/` archiviert und dann von der Quelle ersetzt.
- Umbenannte, inhaltsgleiche Dateien werden über Basename/Stem+Größe bzw.
  Größe+mtime wiedererkannt und im Ziel umbenannt, statt doppelt zu kopieren.
  Inhaltliche Prüfungen per Hash sind bewusst nicht Teil des schnellen MVP.
- Vorschau-Plan liegt unter `library_dir/data/backup_plan_<stamp>.json`.

## Entfernte persönliche Regeln

Der Klon enthält keine hardcodierten privaten Ordnernamen, keine Personennamen
als Ausschlusslisten, keine festen Länder-/Orts-Listen und keine projektspezifischen
Pfade. Stattdessen gibt es generische, konfigurierbare Filter und optionale
manuelle Ortsregeln. Screenshot-Erkennung und die generischen
Online-only-Schutzmechanismen sind erhalten.

## Grenzen dieses MVP

- Keine Netzwerk-Geocodierung; nur GPS, Ordner-Anker und `places.manual`.
- Keine automatische GPX-/Timeline-Übernahme.
- Video-Proxys nutzen macOS `avconvert`/VLC und laufen nur auf macOS.
- Online-only-Dateien werden nicht heruntergeladen, sondern nur als
  unverortete/ungeprüfte Datensätze geführt.
- Kein fertiges signiertes App-Bundle, keine Lizenz-/Kaufabwicklung.
- Die Karten-UI und die Offline-Basemap sind als generische Assets
  übernommen; siehe `THIRD_PARTY_NOTICES.md`.

## Tests

```bash
python tests/test_smoke.py
```

Der Smoke-Test erzeugt synthetische Fotos mit EXIF-GPS, prüft
Snapshot→Scan→Preview→Build und testet den Backup-Sync inklusive
Spiegel-Löschung, Archivierung und „keine Löschung außerhalb der Spiegel-Globs“.
