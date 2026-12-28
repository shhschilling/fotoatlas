"""Safe, resumable photo-tree sync to a backup target.

Additive by default. Deletion only happens inside paths matching the
configured ``backup.mirror_globs``. The source tree is never modified.
"""
from __future__ import annotations

import collections
import fnmatch
import json
import os
import shutil
import time
import unicodedata
from pathlib import Path

from .config import load_config

ARCHIVE_DIR = "_smartsync_conflicts"
DATALESS_FLAG = 0x40000000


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
            files[rel] = {"size": st.st_size, "mtime": int(st.st_mtime)}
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
    mirror_patterns = cfg["backup"].get("mirror_globs") or []
    updates = []
    unchanged = 0
    mirror_missing = []
    source_only = []
    for p in sorted(M):
        q = Dn.get(norm_rel(p))
        if q is None:
            (mirror_missing if is_mirror(p, mirror_patterns) else source_only).append(p)
            continue
        if M[p]["size"] != D[q]["size"]:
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
    for q in target_only:
        sz = D[q]["size"]
        by_name_size[(basename_norm(q), sz)].append(q)
        by_stem_size[(stem_norm(q), sz)].append(q)
        by_size_mtime[(sz, D[q]["mtime"])].append(q)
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
    for p in sorted(mirror_missing):
        copies.append({"path": p, "size": M[p]["size"], "reason": "mirror-missing"})
    for p in sorted(unresolved):
        copies.append({"path": p, "size": M[p]["size"], "reason": "content-missing"})
    summary = {
        "source_files": len(M),
        "target_files": len(D),
        "unchanged_same_path": unchanged,
        "updates": len(updates),
        "update_bytes": sum(u["source_size"] for u in updates),
        "renames": len(renames),
        "rename_bytes": sum(r["size"] for r in renames),
        "renames_from_mirror": sum(1 for r in renames if is_mirror(r["old"], mirror_patterns)),
        "copies": len(copies),
        "copy_bytes": sum(c["size"] for c in copies),
        "copy_mirror": sum(1 for c in copies if c["reason"] == "mirror-missing"),
        "deleted_files": len(deleted_files),
        "delete_dirs": len(delete_dirs),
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
        "deletions": deleted_files,
        "delete_dirs": delete_dirs,
        "mkdirs": mkdirs,
    }


def _copy_one(source_root, target_root, rel, archive_conflicts=True):
    src = Path(source_root) / rel
    dst = Path(target_root) / rel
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
    for rel in plan.get("deletions", []):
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
