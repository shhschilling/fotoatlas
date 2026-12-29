"""Safe, resumable photo-tree sync to a backup target.

Additive by default. Deletion only happens inside paths matching the
configured ``backup.mirror_globs``. The source tree is never modified.
"""
from __future__ import annotations

import collections
import difflib
import fnmatch
import json
import os
import re
import shutil
import time
import unicodedata
from pathlib import Path

from .config import load_config

ARCHIVE_DIR = "_smartsync_conflicts"
DATALESS_FLAG = 0x40000000
NEAR_ABS = 20000
NEAR_REL = 0.02
MEDIA_EXT = {
    ".jpg", ".jpeg", ".png", ".gif", ".tif", ".tiff", ".bmp", ".webp",
    ".heic", ".heif", ".dng", ".nef", ".cr2", ".cr3", ".arw", ".raf",
    ".rw2", ".orf", ".pef", ".srw", ".mp4", ".mov", ".avi", ".mts",
    ".m2ts", ".3gp", ".m4v", ".mpg", ".mpeg", ".wmv", ".mkv",
}


def log(*args):
    print(time.strftime("%H:%M:%S"), *args, flush=True)


def norm_rel(path):
    return unicodedata.normalize("NFC", path).casefold()


def basename_norm(path):
    return norm_rel(os.path.basename(path))


def stem_norm(path):
    name = unicodedata.normalize("NFC", os.path.basename(path))
    name = name.split(" - ")[0]
    return norm_rel(os.path.splitext(name)[0])


def near_size(a, b):
    diff = abs(a - b)
    return diff == 0 or diff <= NEAR_ABS or diff / max(a, b, 1) <= NEAR_REL


def folder_key(name):
    n = unicodedata.normalize("NFD", name)
    n = "".join(c for c in n if unicodedata.category(c) != "Mn").casefold()
    n = re.sub(r"^[0-9_]+", "", n)
    return re.sub(r"[^a-z0-9]+", "", n)


def folder_tokens(name):
    n = unicodedata.normalize("NFD", name)
    n = "".join(c for c in n if unicodedata.category(c) != "Mn").casefold()
    n = re.sub(r"^[0-9_]+", "", n)
    return [t for t in re.split(r"[^a-z0-9]+", n) if t]


def date_prefix(name):
    m = re.match(r"(\d{8})", name)
    return m.group(1) if m else None


def _dir_tokens(path):
    d = unicodedata.normalize("NFD", os.path.dirname(path))
    d = "".join(c for c in d if unicodedata.category(c) != "Mn").casefold()
    return {t for t in re.split(r"[^a-z0-9]+", d) if len(t) > 1 and not t.isdigit()}


def path_sim(a, b):
    da = norm_rel(os.path.dirname(a))
    db = norm_rel(os.path.dirname(b))
    ratio = difflib.SequenceMatcher(None, da, db).ratio()
    return (1 if da == db else 0, len(_dir_tokens(a) & _dir_tokens(b)), ratio)


def find_obsolete_dirs(D, DD, MD, DDn):
    """Old target folder names whose newer source-named sibling is on target."""
    MDn = {norm_rel(d) for d in MD}
    mac_by_parent = collections.defaultdict(list)
    for md in MD:
        mac_by_parent[norm_rel(os.path.dirname(md))].append(md)
    obsolete = sorted(
        d for d in DD
        if d and norm_rel(d) not in MDn
    )
    top = [
        d for d in obsolete
        if not any(d != a and norm_rel(d).startswith(norm_rel(a) + "/") for a in obsolete)
    ]
    out = []
    for d in top:
        parent = os.path.dirname(d)
        basen = os.path.basename(d)
        dt = folder_tokens(basen)
        dp = date_prefix(basen)
        key = folder_key(basen)
        nested_year = bool(re.fullmatch(r"\d{4}", basen)) and os.path.basename(parent) == basen
        matches = []
        for md in mac_by_parent.get(norm_rel(parent), []):
            if norm_rel(md) not in DDn:
                continue
            mn = os.path.basename(md)
            mt = folder_tokens(mn)
            if not mt:
                continue
            mkey = folder_key(mn)
            more_info = len(mt) > len(dt) or (len(mt) == len(dt) and len(mkey) > len(key))
            subset = bool(set(dt)) and set(dt) <= set(mt) and len(set(mt)) > len(set(dt))
            same_date = bool(dp and date_prefix(mn) == dp)
            date_only = not dt and same_date
            same_name = same_date and key == mkey
            prefix = same_date and len(key) > 2 and mkey.startswith(key)
            fuzzy = same_date and len(key) > 2 and difflib.SequenceMatcher(None, key, mkey).ratio() >= 0.6
            if (subset and more_info) or date_only or same_name or prefix or fuzzy:
                matches.append(md)
        if not matches and not nested_year:
            continue
        prefix_norm = norm_rel(d) + "/"
        files = [q for q in D if norm_rel(q).startswith(prefix_norm)]
        out.append({
            "dir": d,
            "files": len(files),
            "bytes": sum(D[q]["size"] for q in files),
            "matches": matches,
            "nested_year": nested_year,
        })
    return out


def _inside(child, parent):
    try:
        return Path(child).resolve().relative_to(Path(parent).resolve()).as_posix()
    except (ValueError, OSError):
        return ""


def _dir_excluded(name, rel_dir, cfg, library_rel, archive_rel, for_sync=True):
    if name.startswith("."):
        return True
    low = name.casefold()
    names = cfg["backup"].get("exclude_dir_names") or []
    if any(fnmatch.fnmatchcase(low, str(pat).casefold()) for pat in names):
        return True
    if library_rel and (rel_dir == library_rel or rel_dir.startswith(library_rel + "/")):
        return True
    if archive_rel and (rel_dir == archive_rel or rel_dir.startswith(archive_rel + "/")):
        return True
    patterns = list(cfg["filters"].get("exclude_globs") or []) + list(cfg["backup"].get("exclude_globs") or [])
    return any(fnmatch.fnmatchcase(rel_dir, p) for p in patterns)


def _file_excluded(rel, name, cfg, library_rel, archive_rel):
    if name.startswith("."):
        return True
    if library_rel and (rel == library_rel or rel.startswith(library_rel + "/")):
        return True
    if archive_rel and (rel == archive_rel or rel.startswith(archive_rel + "/")):
        return True
    patterns = list(cfg["filters"].get("exclude_globs") or []) + list(cfg["backup"].get("exclude_globs") or [])
    return any(fnmatch.fnmatchcase(rel, p) for p in patterns)


def scan_tree(root, cfg, library_rel="", archive_rel=""):
    files = {}
    dirs = set()
    root = Path(root)
    if not root.is_dir():
        return files, dirs
    for dp, dns, fns in os.walk(root):
        rel_dir = os.path.relpath(dp, root).replace(os.sep, "/")
        dns[:] = sorted(
            d for d in dns
            if not _dir_excluded(d, d if rel_dir == "." else rel_dir + "/" + d, cfg, library_rel, archive_rel)
        )
        if rel_dir != ".":
            dirs.add(rel_dir)
        for name in sorted(fns):
            rel = name if rel_dir == "." else rel_dir + "/" + name
            if _file_excluded(rel, name, cfg, library_rel, archive_rel):
                continue
            try:
                st = os.lstat(os.path.join(dp, name))
            except OSError:
                continue
            files[rel] = {
                "size": st.st_size,
                "mtime": int(st.st_mtime),
                "dataless": bool(getattr(st, "st_flags", 0) & DATALESS_FLAG),
            }
    return files, dirs


def is_mirror(rel, patterns):
    for pat in patterns or []:
        pat = str(pat).replace("\\", "/")
        if fnmatch.fnmatchcase(rel, pat):
            return True
        if pat.endswith("/**") and fnmatch.fnmatchcase(rel, pat[:-3]):
            return True
        if not any(ch in pat for ch in "*?[") and (
            rel == pat or rel.startswith(pat.rstrip("/") + "/")
        ):
            return True
    return False


def build_backup_plan(cfg, stamp=None):
    source = Path(cfg["photos_root"])
    target_text = cfg["backup"].get("target_root") or ""
    if not target_text:
        raise ValueError("config: backup.target_root is required for sync")
    target = Path(target_text)
    if target.resolve() == source.resolve():
        raise ValueError("backup.target_root must differ from photos_root")
    if _inside(target, source):
        raise ValueError("backup.target_root must not be inside photos_root")
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    library_rel = _inside(cfg["library_dir"], source)
    if library_rel == ".":
        library_rel = ""
    archive_rel = _inside(target / ARCHIVE_DIR, target)
    log("scanning source", source)
    M, MD = scan_tree(source, cfg, library_rel=library_rel)
    log("scanning backup target", target)
    D, DD = scan_tree(target, cfg, library_rel=library_rel, archive_rel=archive_rel)
    log(f"source files={len(M)}, target files={len(D)}")
    Mn = {norm_rel(p): p for p in M}
    Dn = {norm_rel(p): p for p in D}
    MDn = {norm_rel(p): p for p in MD}
    DDn = {norm_rel(p): p for p in DD}
    target_files_total = len(D)
    obsolete_dirs = find_obsolete_dirs(D, DD, MD, DDn)
    obsolete_prefixes = tuple(norm_rel(o["dir"]) + "/" for o in obsolete_dirs)
    obsolete_files = sum(o["files"] for o in obsolete_dirs)
    obsolete_bytes = sum(o["bytes"] for o in obsolete_dirs)
    if obsolete_prefixes:
        D = {q: v for q, v in D.items() if not norm_rel(q).startswith(obsolete_prefixes)}
        Dn = {norm_rel(q): q for q in D}
    log(f"obsolete folders to delete: {len(obsolete_dirs)} ({obsolete_files} files, {obsolete_bytes / 1e9:.2f} GB)")
    mirror_patterns = cfg["backup"].get("mirror_globs") or []
    updates = []
    download_skipped_updates = []
    unchanged = 0
    mirror_missing = []
    source_only = []
    for p in sorted(M):
        q = Dn.get(norm_rel(p))
        if q is None:
            (mirror_missing if is_mirror(p, mirror_patterns) else source_only).append(p)
            continue
        if M[p]["size"] != D[q]["size"]:
            if M[p].get("dataless"):
                download_skipped_updates.append({
                    "path": p, "size": M[p]["size"], "reason": "online-only source",
                })
            else:
                updates.append({
                    "path": p, "target_path": q, "reason": "size",
                    "source_size": M[p]["size"], "target_size": D[q]["size"],
                    "archive": f"{ARCHIVE_DIR}/{stamp}/{q}",
                })
        else:
            unchanged += 1
    target_only = sorted(q for q in D if norm_rel(q) not in Mn)
    target_only_set = set(target_only)
    by_name_size = collections.defaultdict(list)
    by_stem_size = collections.defaultdict(list)
    by_size_mtime = collections.defaultdict(list)
    by_stem_all = collections.defaultdict(list)
    by_name_all = collections.defaultdict(list)
    for q in target_only:
        sz = D[q]["size"]
        by_name_size[(basename_norm(q), sz)].append(q)
        by_stem_size[(stem_norm(q), sz)].append(q)
        by_size_mtime[(sz, D[q]["mtime"])].append(q)
        by_stem_all[stem_norm(q)].append(q)
        by_name_all[basename_norm(q)].append(q)
    M_by_name_size = collections.defaultdict(list)
    M_by_stem_size = collections.defaultdict(list)
    M_by_size_mtime = collections.defaultdict(list)
    M_by_stem = collections.defaultdict(list)
    M_by_name = collections.defaultdict(list)
    for p in M:
        sz = M[p]["size"]
        M_by_name_size[(basename_norm(p), sz)].append(p)
        M_by_stem_size[(stem_norm(p), sz)].append(p)
        M_by_size_mtime[(sz, M[p]["mtime"])].append(p)
        M_by_stem[stem_norm(p)].append(p)
        M_by_name[basename_norm(p)].append(p)
    used = set()
    renames = []
    unresolved = []

    def pick(p, candidates, allow_multi=True):
        candidates = [q for q in candidates if q not in used]
        if not candidates:
            return None
        if len(candidates) == 1:
            return candidates[0]
        same_dir = [q for q in candidates if os.path.dirname(q) == os.path.dirname(p)]
        if len(same_dir) == 1:
            return same_dir[0]
        if allow_multi:
            same_mtime = [q for q in candidates if D[q]["mtime"] == M[p]["mtime"]]
            if same_mtime and len(same_mtime) == len(candidates):
                top = p.split("/")[0]
                same_top = [q for q in same_mtime if q.startswith(top + "/")]
                return sorted(same_top or same_mtime, key=lambda x: (len(x), x))[0]
        return None

    def pick_near(p, candidates):
        candidates = [q for q in candidates if q not in used]
        if not candidates:
            return None
        if len(candidates) == 1:
            return candidates[0]
        return max(candidates, key=lambda q: (
            path_sim(q, p), -abs(D[q]["size"] - M[p]["size"]), -len(q), q))

    for p in source_only:
        q = pick(p, by_name_size.get((basename_norm(p), M[p]["size"]), []))
        if q is not None:
            used.add(q)
            renames.append({"old": q, "new": p, "size": M[p]["size"], "match": "basename+size"})
        else:
            unresolved.append(p)
    remaining = []
    for p in unresolved:
        q = pick(p, by_stem_size.get((stem_norm(p), M[p]["size"]), []))
        if q is not None:
            used.add(q)
            renames.append({"old": q, "new": p, "size": M[p]["size"], "match": "stem+size"})
        else:
            remaining.append(p)
    unresolved = remaining
    remaining = []
    for p in unresolved:
        q = pick(p, by_size_mtime.get((M[p]["size"], M[p]["mtime"]), []))
        if q is not None:
            used.add(q)
            renames.append({"old": q, "new": p, "size": M[p]["size"], "match": "size+mtime"})
        else:
            remaining.append(p)
    unresolved = remaining
    # Same stem/basename with a small metadata-only size change in the same
    # year (renamed folder with more location info in its name).
    remaining = []
    for p in unresolved:
        if os.path.splitext(p)[1].lower() not in MEDIA_EXT:
            remaining.append(p)
            continue
        cands = set(by_stem_all.get(stem_norm(p), []))
        cands.update(by_name_all.get(basename_norm(p), []))
        year = p.split("/", 1)[0]
        cands = [
            q for q in cands
            if q not in used
            and q.split("/", 1)[0] == year
            and os.path.splitext(q)[1].lower() in MEDIA_EXT
            and near_size(D[q]["size"], M[p]["size"])
        ]
        q = pick_near(p, cands)
        if q is not None:
            used.add(q)
            renames.append({
                "old": q, "new": p, "size": M[p]["size"],
                "match": "near-stem" + ("+near-size" if D[q]["size"] != M[p]["size"] else ""),
                "near_size": D[q]["size"] != M[p]["size"],
            })
        else:
            remaining.append(p)
    unresolved = remaining

    def choose_source_target(q, candidates):
        if not candidates:
            return None
        if len(candidates) == 1:
            return candidates[0]
        hyear = q.split("/", 1)[0]
        return max(candidates, key=lambda p: (
            1 if p.split("/", 1)[0] == hyear else 0,
            path_sim(q, p),
            -abs(M[p]["size"] - D[q]["size"]),
            -len(p), p,
        ))

    def find_duplicate_target(q):
        cands = M_by_name_size.get((basename_norm(q), D[q]["size"]), [])
        if cands:
            return choose_source_target(q, cands), "basename+size"
        cands = M_by_stem_size.get((stem_norm(q), D[q]["size"]), [])
        if cands:
            return choose_source_target(q, cands), "stem+size"
        if os.path.splitext(q)[1].lower() in MEDIA_EXT:
            cands = M_by_size_mtime.get((D[q]["size"], D[q]["mtime"]), [])
            if cands:
                return choose_source_target(q, cands), "size+mtime"
            cands = set(M_by_stem.get(stem_norm(q), []))
            cands.update(M_by_name.get(basename_norm(q), []))
            year = q.split("/", 1)[0]
            cands = [
                p for p in cands
                if os.path.splitext(p)[1].lower() in MEDIA_EXT
                and p.split("/", 1)[0] == year
                and near_size(D[q]["size"], M[p]["size"])
            ]
            if cands:
                return choose_source_target(q, sorted(cands)), "near-stem"
        return None, None

    duplicate_deletions = []
    for q in target_only:
        if q in used or is_mirror(q, mirror_patterns):
            continue
        p, method = find_duplicate_target(q)
        if p is not None:
            duplicate_deletions.append({"path": q, "target": p, "reason": method})

    deleted_files = sorted(
        q for q in target_only if is_mirror(q, mirror_patterns) and q not in used
    )
    delete_dirs = sorted(
        (d for d in DD if is_mirror(d, mirror_patterns) and norm_rel(d) not in MDn),
        key=lambda x: (-x.count("/"), x),
    )
    mkdirs = sorted(
        (d for d in MD if norm_rel(d) not in DDn),
        key=lambda x: (x.count("/"), x),
    )
    copies = []
    download_skipped = list(download_skipped_updates)
    for p in sorted(mirror_missing):
        if M[p].get("dataless"):
            download_skipped.append({"path": p, "size": M[p]["size"], "reason": "online-only source"})
        else:
            copies.append({"path": p, "size": M[p]["size"], "reason": "mirror-missing"})
    for p in sorted(unresolved):
        if M[p].get("dataless"):
            download_skipped.append({"path": p, "size": M[p]["size"], "reason": "online-only source"})
        else:
            copies.append({"path": p, "size": M[p]["size"], "reason": "content-missing"})
    deletions = list(deleted_files) + duplicate_deletions
    summary = {
        "source_files": len(M),
        "target_files": target_files_total,
        "obsolete_dirs": len(obsolete_dirs),
        "obsolete_dir_files": obsolete_files,
        "obsolete_dir_bytes": obsolete_bytes,
        "unchanged_same_path": unchanged,
        "updates": len(updates),
        "update_bytes": sum(u["source_size"] for u in updates),
        "renames": len(renames),
        "rename_bytes": sum(r["size"] for r in renames),
        "renames_from_mirror": sum(1 for r in renames if is_mirror(r["old"], mirror_patterns)),
        "copies": len(copies),
        "copy_bytes": sum(c["size"] for c in copies),
        "copy_mirror": sum(1 for c in copies if c["reason"] == "mirror-missing"),
        "deleted_files": len(deletions),
        "delete_dirs": len(delete_dirs),
        "download_skipped": len(download_skipped),
        "mkdirs": len(mkdirs),
    }
    return {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "stamp": stamp,
        "source_root": str(source),
        "target_root": str(target),
        "mirror_globs": list(mirror_patterns),
        "summary": summary,
        "updates": updates,
        "renames": renames,
        "copies": copies,
        "deletions": deletions,
        "delete_dirs": delete_dirs,
        "obsolete_dirs": obsolete_dirs,
        "download_skipped": download_skipped,
        "mkdirs": mkdirs,
    }


def _copy_one(source_root, target_root, rel, archive_conflicts=True):
    src = Path(source_root) / rel
    dst = Path(target_root) / rel
    try:
        st = src.stat()
    except OSError as exc:
        return exc
    if getattr(st, "st_flags", 0) & DATALESS_FLAG:
        return OSError("online-only source file; refusing to download")
    for attempt in range(3):
        tmp = dst.with_name(f".{dst.name}.atlas-tmp-{os.getpid()}-{attempt}")
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(str(src), str(tmp))
            try:
                shutil.copystat(str(src), str(tmp))
            except OSError:
                pass
            if tmp.stat().st_size != src.stat().st_size:
                raise OSError("copy size mismatch")
            os.replace(str(tmp), str(dst))
            return None
        except OSError as exc:
            try:
                tmp.unlink()
            except OSError:
                pass
            if attempt == 2:
                return exc
            time.sleep(1 + attempt)
    return OSError("copy failed")


def apply_backup_plan(plan):
    source = Path(plan["source_root"])
    target = Path(plan["target_root"])
    counts = collections.Counter()
    errors = []
    for rel in plan.get("mkdirs", []):
        try:
            (target / rel).mkdir(parents=True, exist_ok=True)
            counts["mkdirs"] += 1
        except OSError as exc:
            errors.append({"step": "mkdir", "path": rel, "error": str(exc)})
    for item in plan.get("obsolete_dirs", []):
        rel = item.get("dir") if isinstance(item, dict) else item
        if not rel:
            continue
        folder = target / rel
        try:
            if folder.is_dir():
                shutil.rmtree(str(folder))
                counts["obsolete_dirs_deleted"] += 1
        except OSError as exc:
            errors.append({"step": "obsolete-rmtree", "path": rel, "error": str(exc)})
    for item in plan.get("updates", []):
        src = target / item["target_path"]
        dst = target / item["archive"]
        try:
            if dst.exists():
                raise FileExistsError(f"archive target exists: {item['archive']}")
            if not src.exists():
                raise FileNotFoundError("target path disappeared")
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.rename(src, dst)
            counts["archived"] += 1
        except OSError as exc:
            errors.append({"step": "archive", "path": item["target_path"], "error": str(exc)})
    for item in plan.get("renames", []):
        src = target / item["old"]
        dst = target / item["new"]
        try:
            if dst.exists():
                raise FileExistsError("rename target exists")
            if not src.exists():
                raise FileNotFoundError("rename source disappeared")
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.rename(src, dst)
            counts["renamed"] += 1
        except OSError as exc:
            errors.append({"step": "rename", "path": item["old"], "error": str(exc)})
            continue
        # Move + refresh: the renamed file may also have changed content or
        # metadata, e.g. approximate GPS EXIF written after the rename. The
        # old target name is only a rename anchor; once the file is moved to
        # its new source path, copy the current source over it when the size
        # differs. This keeps the target current without creating a duplicate.
        try:
            source_file = source / item["new"]
            if source_file.exists() and source_file.stat().st_size != dst.stat().st_size:
                err = _copy_one(source, target, item["new"])
                if err is None:
                    counts["refreshed_after_rename"] += 1
                else:
                    errors.append({
                        "step": "refresh",
                        "path": item["new"],
                        "error": str(err),
                    })
        except OSError as exc:
            errors.append({
                "step": "refresh-stat",
                "path": item["new"],
                "error": str(exc),
            })
    for item in plan.get("copies", []):
        err = _copy_one(source, target, item["path"])
        if err is None:
            counts["copied"] += 1
        else:
            errors.append({"step": "copy", "path": item["path"], "error": str(err)})
    for item in plan.get("updates", []):
        archive_exists = (target / item["archive"]).exists()
        old_exists = (target / item["target_path"]).exists()
        if not archive_exists and old_exists:
            errors.append({"step": "update", "path": item["path"], "error": "archive missing; update skipped"})
            continue
        err = _copy_one(source, target, item["path"])
        if err is None:
            counts["updated"] += 1
        else:
            errors.append({"step": "update", "path": item["path"], "error": str(err)})
    for item in plan.get("deletions", []):
        if isinstance(item, dict):
            rel = item.get("path")
            target_rel = item.get("target")
            if target_rel and not (target / target_rel).exists():
                counts["delete_skipped_target_missing"] += 1
                continue
        else:
            rel = item
        try:
            (target / rel).unlink()
            counts["deleted"] += 1
        except OSError as exc:
            errors.append({"step": "delete", "path": rel, "error": str(exc)})
    for rel in plan.get("delete_dirs", []):
        try:
            (target / rel).rmdir()
            counts["deleted_dirs"] += 1
        except OSError as exc:
            errors.append({"step": "rmdir", "path": rel, "error": str(exc)})
    return {"counts": dict(counts), "errors": errors}


def run_sync(cfg, apply_plan_path=None):
    if apply_plan_path:
        plan = json.loads(Path(apply_plan_path).read_text(encoding="utf-8"))
        result = apply_backup_plan(plan)
        result["plan"] = str(apply_plan_path)
        result["applied_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        lib = Path(cfg["library_dir"])
        lib.mkdir(parents=True, exist_ok=True)
        out = lib / "data" / f"backup_result_{plan.get('stamp', time.strftime('%Y%m%d-%H%M%S'))}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(result["counts"], ensure_ascii=False), flush=True)
        print(f"errors: {len(result['errors'])}; result: {out}", flush=True)
        return result
    plan = build_backup_plan(cfg)
    out = Path(cfg["library_dir"]) / "data" / f"backup_plan_{plan['stamp']}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(plan["summary"], ensure_ascii=False, indent=2), flush=True)
    print("plan:", out, flush=True)
    return plan
