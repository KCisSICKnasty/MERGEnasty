"""
Scriptable front end for MERGEnasty.

Same engine as the GUI and console front ends, but driven by arguments so a
build, a fixture test, or another tool can call it without a prompt:

    mergenasty inspect <plugin-or-folder>... [--data DIR] [--scan DIR] [--json]
    mergenasty esl <plugin>
    mergenasty merge <mod-folder>... --name NAME --out DIR [--esl auto|yes|no]
    mergenasty manifest create DIR [--out FILE] [--exclude PATTERN]...
    mergenasty manifest verify FILE [--root DIR] [--strict]
    mergenasty rollback FILE [--force]
    mergenasty verify DIR [--manifest FILE] [--data DIR]

Exit codes: 0 clean, 1 bad input or usage, 2 merge failed, 3 verification
failed. Human output goes to stdout; progress and errors go to stderr so
`--json` output stays parseable.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
from collections import Counter
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .esp import binary
from .esp import esl
from .ba2 import archive as ba2_archive
from . import delta as delta_mod
from . import masters as masters_mod
from . import sarif as sarif_mod
from . import tui as tui_mod
from . import ui as ui_mod
from . import z3_proof

SCHEMA = 1
TOOL = "MERGEnasty"
MANIFEST_SUFFIX = "_manifest.json"
CHUNK = 1024 * 1024
PLUGIN_EXTS = (".esp", ".esm", ".esl")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(CHUNK)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def _rel(path: str, root: str) -> str:
    return os.path.relpath(path, root).replace("\\", "/")


def _walk_files(root: str, exclude: Sequence[str] = ()) -> List[str]:
    patterns = [re.compile(p) for p in exclude]
    found: List[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for fn in sorted(filenames):
            full = os.path.join(dirpath, fn)
            rel = _rel(full, root)
            if any(p.search(rel) for p in patterns):
                continue
            found.append(full)
    return found


def build_manifest(root: str, exclude: Sequence[str] = ()) -> Dict:
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError(f"not a folder: {root}")
    files = []
    total = 0
    for full in _walk_files(root, exclude):
        size = os.path.getsize(full)
        total += size
        files.append({
            "path": _rel(full, root),
            "bytes": size,
            "sha256": _sha256_file(full),
        })
    files.sort(key=lambda item: item["path"])
    digest = hashlib.sha256()
    for item in files:
        digest.update(item["path"].encode("utf-8"))
        digest.update(b"\x00")
        digest.update(item["sha256"].encode("ascii"))
        digest.update(b"\n")
    return {
        "schema": SCHEMA,
        "tool": TOOL,
        "root_name": os.path.basename(root),
        "file_count": len(files),
        "total_bytes": total,
        "content_hash": digest.hexdigest(),
        "files": files,
    }


def write_manifest(root: str, out_path: str, exclude: Sequence[str] = ()) -> Dict:
    manifest = build_manifest(root, exclude)
    parent = os.path.dirname(os.path.abspath(out_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(manifest, fh, indent=2, sort_keys=True)
        fh.write("\n")
    return manifest


def load_manifest(path: str) -> Dict:
    with open(path, "r", encoding="utf-8") as fh:
        manifest = json.load(fh)
    if not isinstance(manifest, dict) or "files" not in manifest:
        raise ValueError(f"not a MERGEnasty manifest: {path}")
    return manifest


def _resolve_root(manifest: Dict, root: Optional[str], manifest_path: str) -> str:
    if root:
        return os.path.abspath(root)
    stored = manifest.get("root")
    if stored and os.path.isdir(stored):
        return stored
    guess = os.path.dirname(os.path.abspath(manifest_path))
    return guess


def verify_manifest(path: str, root: Optional[str] = None, strict: bool = False) -> Dict:
    manifest = load_manifest(path)
    base = _resolve_root(manifest, root, path)
    missing = []
    changed = []
    checked = 0
    digest = hashlib.sha256()
    for item in manifest["files"]:
        full = os.path.join(base, *item["path"].split("/"))
        if not os.path.isfile(full):
            missing.append(item["path"])
            digest.update(item["path"].encode("utf-8"))
            digest.update(b"\x00")
            digest.update(b"MISSING\n")
            continue
        checked += 1
        actual = _sha256_file(full)
        digest.update(item["path"].encode("utf-8"))
        digest.update(b"\x00")
        digest.update(actual.encode("ascii"))
        digest.update(b"\n")
        if actual != item["sha256"]:
            changed.append(item["path"])
    extra = []
    if strict:
        listed = {item["path"] for item in manifest["files"]}
        manifest_name = os.path.basename(os.path.abspath(path))
        for full in _walk_files(base):
            rel = _rel(full, base)
            if rel in listed or rel == manifest_name:
                continue
            extra.append(rel)
    ok = not missing and not changed and not extra
    return {
        "ok": ok,
        "root": base,
        "checked": checked,
        "missing": missing,
        "changed": changed,
        "extra": extra,
        "content_hash": manifest.get("content_hash"),
        "content_hash_recomputed": digest.hexdigest(),
        "content_hash_match": digest.hexdigest() == manifest.get("content_hash"),
    }


def rollback(manifest_path: str, root: Optional[str] = None, force: bool = False,
             dry_run: bool = False) -> Dict:
    manifest = load_manifest(manifest_path)
    base = _resolve_root(manifest, root, manifest_path)
    mismatched = []
    for item in manifest["files"]:
        full = os.path.join(base, *item["path"].split("/"))
        if os.path.isfile(full) and not force and _sha256_file(full) != item["sha256"]:
            mismatched.append(item["path"])
    if mismatched:
        return {
            "ok": False,
            "root": base,
            "removed": [],
            "skipped_missing": [],
            "failed": [f"changed since the manifest: {path}" for path in mismatched],
            "folders_pruned": 0,
            "restored": [],
        }
    if dry_run:
        backup = manifest.get("backup") or {}
        existing = [item["path"] for item in manifest["files"]
                    if os.path.isfile(os.path.join(base, *item["path"].split("/")))]
        return {
            "ok": True,
            "dry_run": True,
            "root": base,
            "removed": [],
            "would_remove": existing,
            "would_restore": [item["path"] for item in backup.get("files", [])],
            "skipped_missing": [item["path"] for item in manifest["files"]
                                if item["path"] not in existing],
            "failed": [],
            "folders_pruned": 0,
            "restored": [],
        }
    removed = []
    skipped = []
    failed = []
    for item in manifest["files"]:
        full = os.path.join(base, *item["path"].split("/"))
        if not os.path.isfile(full):
            skipped.append(item["path"])
            continue
        try:
            os.remove(full)
            removed.append(item["path"])
        except OSError as exc:
            failed.append(f"{item['path']}: {exc}")
    restored = []
    backup = manifest.get("backup") or {}
    backup_dir = backup.get("dir")
    if backup_dir and os.path.isdir(backup_dir):
        for item in backup.get("files", []):
            source = os.path.join(backup_dir, *item["path"].split("/"))
            target = os.path.join(base, *item["path"].split("/"))
            if not os.path.isfile(source):
                failed.append(f"backup missing: {item['path']}")
                continue
            if _sha256_file(source) != item["sha256"]:
                failed.append(f"backup changed: {item['path']}")
                continue
            os.makedirs(os.path.dirname(target) or base, exist_ok=True)
            with open(source, "rb") as src, open(target, "wb") as dst:
                dst.write(src.read())
            if _sha256_file(target) == item["sha256"]:
                restored.append(item["path"])
            else:
                failed.append(f"restored copy failed verification: {item['path']}")
    pruned = 0
    for dirpath, dirnames, filenames in os.walk(base, topdown=False):
        if dirpath == base:
            continue
        if not os.listdir(dirpath):
            try:
                os.rmdir(dirpath)
                pruned += 1
            except OSError:
                pass
    return {
        "ok": not failed,
        "root": base,
        "removed": removed,
        "skipped_missing": skipped,
        "failed": failed,
        "folders_pruned": pruned,
        "restored": restored,
    }


def _plugin_header_info(plugin: binary.Plugin) -> Dict:
    hedr = plugin.header.find(b"HEDR") or b""
    version = None
    num_records = None
    next_object_id = None
    if len(hedr) >= 12:
        version, num_records, next_object_id = struct.unpack_from("<fII", hedr, 0)
    return {
        "version": round(version, 4) if version is not None else None,
        "hedr_num_records": num_records,
        "hedr_next_object_id": next_object_id,
        "flags": f"0x{plugin.header.flags:08X}",
        "is_master": bool(plugin.header.flags & 0x1),
        "is_light": bool(plugin.header.flags & 0x200),
        "localized": bool(plugin.header.flags & 0x80),
    }


def _count_groups(nodes) -> int:
    total = 0
    for node in nodes:
        if isinstance(node, binary.Group):
            total += 1 + _count_groups(node.children)
    return total


def _find_master(name: str, folders: Sequence[str], own_folder: str) -> Optional[str]:
    for folder in list(folders) + [own_folder]:
        if not folder or not os.path.isdir(folder):
            continue
        direct = os.path.join(folder, name)
        if os.path.isfile(direct):
            return direct
        try:
            for fn in os.listdir(folder):
                if fn.lower() == name.lower():
                    candidate = os.path.join(folder, fn)
                    if os.path.isfile(candidate):
                        return candidate
        except OSError:
            continue
    return None


def inspect_plugin(path: str, data_folders: Sequence[str] = (),
                   scan_folders: Sequence[str] = ()) -> Dict:
    result: Dict = {
        "path": os.path.abspath(path),
        "ok": False,
        "checks": [],
        "plugin": {},
        "esl": {},
        "pex": {},
        "assets": {},
    }

    def check(level: str, code: str, message: str) -> None:
        result["checks"].append({"level": level, "code": code, "message": message})

    try:
        with open(path, "rb") as fh:
            data = fh.read()
        plugin = binary.load_plugin(data, os.path.basename(path))
    except Exception as exc:
        check("error", "parse", f"cannot parse plugin: {exc}")
        return result

    result["ok"] = True
    result["bytes"] = len(data)
    header = _plugin_header_info(plugin)
    records = list(plugin.iter_records())
    groups = _count_groups(plugin.top_groups)
    type_counts = Counter(rec.type.decode("cp1252", "replace") for rec in records)
    self_index = len(plugin.masters)
    own = [rec for rec in records if (rec.form_id >> 24) == self_index]
    local_ids = [rec.form_id & 0x00FFFFFF for rec in own]
    duplicates = [f"0x{form_id:08X}" for form_id, count in Counter(rec.form_id for rec in own).items() if count > 1]
    over_limit = sorted({local for local in local_ids if local > 0xFFF})

    esl_result = esl.check_eligibility(plugin)
    result["plugin"] = {
        "filename": os.path.basename(path),
        "header": header,
        "masters": list(plugin.masters),
        "self_index": self_index,
        "records": len(records),
        "groups": groups,
        "hedr_count_matches": header["hedr_num_records"] == len(records) + groups,
        "types": dict(sorted(type_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
        "own_records": len(own),
        "own_max_local_id": max(local_ids) if local_ids else 0,
        "own_min_local_id": min(local_ids) if local_ids else 0,
        "own_over_limit": [f"0x{value:X}" for value in over_limit[:50]],
        "own_over_limit_count": len(over_limit),
        "duplicate_form_ids": duplicates[:50],
        "duplicate_form_id_count": len(duplicates),
        "new_cell_or_wrld": sum(1 for rec in own if rec.type in (b"CELL", b"WRLD")),
    }
    result["esl"] = {
        "flagged": bool(plugin.header.flags & binary.FLAG_LIGHT_MASTER),
        "eligible": esl_result.eligible,
        "new_record_count": esl_result.new_record_count,
        "max_new_object_id": f"0x{esl_result.max_new_object_id:X}",
        "headroom": 0xFFF - esl_result.max_new_object_id,
        "blocking": list(esl_result.reasons_blocking),
        "cautions": list(esl_result.cautions),
    }

    if header["version"] != 1.0:
        check("warn", "header_version", f"HEDR version is {header['version']}, not 1.0")
    if not result["plugin"]["hedr_count_matches"]:
        check("warn", "hedr_count",
              f"HEDR record count {header['hedr_num_records']} != actual records+groups {len(records) + groups}")
    if result["plugin"]["duplicate_form_id_count"]:
        check("error", "duplicate_form_ids",
              f"{len(duplicates)} duplicate FormID(s) among own records")
    if result["esl"]["flagged"] and not esl_result.eligible:
        check("error", "esl_over_limit",
              f"light flag set but {len(over_limit)} own object ID(s) exceed 0xFFF")
    if esl_result.eligible and not result["esl"]["flagged"]:
        check("info", "esl_candidate",
              f"ESL eligible with {result['esl']['headroom']} object ID(s) of headroom")
    if not esl_result.eligible:
        check("info", "esl_blocked", esl_result.reasons_blocking[0] if esl_result.reasons_blocking else "not eligible")
    for caution in esl_result.cautions:
        check("warn", "esl_caution", caution)

    missing_masters = []
    for master in plugin.masters:
        if not _find_master(master, data_folders, os.path.dirname(os.path.abspath(path))):
            missing_masters.append(master)
    result["plugin"]["missing_masters"] = missing_masters
    if missing_masters:
        check("warn", "missing_masters", f"{len(missing_masters)} master(s) not found in the searched folders")

    if scan_folders:
        result["pex"] = _scan_pex(scan_folders, [(os.path.basename(path), plugin)])
        for item in result["pex"].get("stale", [])[:10]:
            check("warn", "pex_hardcoded_formid",
                  f"{item['file']} contains hardcoded FormID {item['form_id']} from {item['plugin']}")

    assets = _audit_assets(os.path.dirname(os.path.abspath(path)))
    result["assets"] = assets
    if assets.get("missing_textures"):
        check("warn", "missing_textures",
              f"{len(assets['missing_textures'])} texture path(s) referenced by BGSM/BGEM/NIF were not found")
    if assets.get("bad_dds"):
        check("error", "bad_dds", f"{len(assets['bad_dds'])} DDS file(s) have an unreadable header")
    if assets.get("cubemaps_wrong_format"):
        check("warn", "cubemap_format",
              f"{len(assets['cubemaps_wrong_format'])} cubemap(s) are not 128x128, mipmapped, uncompressed")

    return result


def _pex_files(folders: Sequence[str]) -> Iterable[Tuple[str, str]]:
    for folder in folders:
        if os.path.isfile(folder) and folder.lower().endswith(".pex"):
            yield os.path.basename(folder), folder
            continue
        if not os.path.isdir(folder):
            continue
        for dirpath, dirnames, filenames in os.walk(folder):
            dirnames.sort()
            for fn in sorted(filenames):
                if fn.lower().endswith(".pex"):
                    full = os.path.join(dirpath, fn)
                    yield _rel(full, folder), full


def _scan_pex(folders: Sequence[str], plugins: Sequence[Tuple[str, binary.Plugin]],
              max_hits: int = 50) -> Dict:
    targets: List[Tuple[str, int]] = []
    for filename, plugin in plugins:
        self_index = len(plugin.masters)
        seen = set()
        for rec in plugin.iter_records():
            if (rec.form_id >> 24) == self_index and rec.form_id not in seen:
                seen.add(rec.form_id)
                targets.append((filename, rec.form_id))
    by_value: Dict[int, str] = {}
    for filename, form_id in targets:
        by_value.setdefault(form_id, filename)
    stale = []
    scanned = 0
    if not by_value:
        return {"scanned": 0, "stale": [], "note": "no own records to look for"}
    for rel, full in _pex_files(folders):
        try:
            with open(full, "rb") as fh:
                data = fh.read()
        except OSError:
            continue
        scanned += 1
        hit_values = []
        view = memoryview(data)
        for offset in range(0, len(data) - 3):
            value = int.from_bytes(view[offset:offset + 4], "little")
            owner = by_value.get(value)
            if owner is not None:
                hit_values.append((value, owner))
                if len(hit_values) >= 8:
                    break
        for value, owner in hit_values:
            stale.append({
                "file": rel,
                "form_id": f"0x{value:08X}",
                "plugin": owner,
            })
            if len(stale) >= max_hits:
                break
        if len(stale) >= max_hits:
            break
    return {"scanned": scanned, "stale": stale}


_BGSM_TEXTURE_KEY = re.compile(r"texture$", re.IGNORECASE)
_NIF_TEXTURE = re.compile(rb"([A-Za-z0-9_\\/ .-]{1,200}\.dds)", re.IGNORECASE)


def _iter_bgsm_paths(value) -> Iterable[str]:
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, str) and _BGSM_TEXTURE_KEY.search(str(key)) and item.lower().endswith(".dds"):
                yield item
            else:
                yield from _iter_bgsm_paths(item)
    elif isinstance(value, list):
        for item in value:
            yield from _iter_bgsm_paths(item)


def _resolve_asset(path: str, roots: Sequence[str]) -> Optional[str]:
    cleaned = path.replace("/", "\\").lstrip("\\")
    variants = [cleaned]
    if cleaned.lower().startswith("textures\\"):
        variants.append(cleaned[len("textures\\"):])
    else:
        variants.append("textures\\" + cleaned)
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        for variant in variants:
            candidate = os.path.join(root, variant)
            if os.path.isfile(candidate):
                return candidate
    return None


def _audit_assets(folder: str) -> Dict:
    result: Dict = {
        "bgsm": 0,
        "nif": 0,
        "dds": 0,
        "missing_textures": [],
        "bad_dds": [],
        "cubemaps_wrong_format": [],
        "note": "texture path checks are case-insensitive best-effort lookups under the mod folder",
    }
    if not os.path.isdir(folder):
        return result
    roots = [folder, os.path.join(folder, "Data")]
    referenced: Dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames.sort()
        for fn in sorted(filenames):
            low = fn.lower()
            full = os.path.join(dirpath, fn)
            if low.endswith((".bgsm", ".bgem")):
                result["bgsm"] += 1
                try:
                    with open(full, "r", encoding="utf-8-sig") as fh:
                        payload = json.load(fh)
                    for texture in _iter_bgsm_paths(payload):
                        referenced.setdefault(texture.lower(), texture)
                except (OSError, ValueError):
                    continue
            elif low.endswith(".nif"):
                result["nif"] += 1
                try:
                    with open(full, "rb") as fh:
                        blob = fh.read()
                except OSError:
                    continue
                for match in _NIF_TEXTURE.finditer(blob):
                    texture = match.group(1).decode("cp1252", "replace").strip()
                    if texture:
                        referenced.setdefault(texture.lower(), texture)
    for texture in sorted(referenced.values()):
        if not _resolve_asset(texture, roots):
            result["missing_textures"].append(texture)
    dds_root = None
    for candidate in (os.path.join(folder, "Textures"), os.path.join(folder, "textures"), os.path.join(folder, "Data", "Textures")):
        if os.path.isdir(candidate):
            dds_root = candidate
            break
    if dds_root:
        for dirpath, dirnames, filenames in os.walk(dds_root):
            dirnames.sort()
            for fn in sorted(filenames):
                if not fn.lower().endswith(".dds"):
                    continue
                result["dds"] += 1
                full = os.path.join(dirpath, fn)
                try:
                    with open(full, "rb") as fh:
                        head = fh.read(148)
                except OSError:
                    continue
                if len(head) < 128 or head[0:4] != b"DDS ":
                    result["bad_dds"].append(_rel(full, folder))
                    continue
                height, width = struct.unpack_from("<II", head, 12)
                mip_count = struct.unpack_from("<I", head, 28)[0]
                pixel_format = struct.unpack_from("<I", head, 84)[0]
                caps2 = struct.unpack_from("<I", head, 112)[0]
                if caps2 & 0x200 and not (width == 128 and height == 128 and mip_count > 1 and pixel_format == 0):
                    result["cubemaps_wrong_format"].append(_rel(full, folder))
    return result


def inspect_paths(paths: Sequence[str], data_folders: Sequence[str] = (),
                  scan_folders: Sequence[str] = ()) -> List[Dict]:
    results = []
    for path in paths:
        if os.path.isdir(path):
            folder_results = []
            for fn in sorted(os.listdir(path)):
                if fn.lower().endswith(PLUGIN_EXTS):
                    folder_results.append(inspect_plugin(os.path.join(path, fn), data_folders,
                                                         scan_folders or [path]))
            if not folder_results:
                folder_results.append({
                    "path": os.path.abspath(path),
                    "ok": False,
                    "checks": [{"level": "error", "code": "no_plugin",
                                "message": "no .esp/.esm/.esl found in this folder"}],
                    "plugin": {},
                    "esl": {},
                    "pex": {},
                    "assets": {},
                })
            results.extend(folder_results)
        else:
            results.append(inspect_plugin(path, data_folders, scan_folders))
    return results


def _print_inspect_human(results: Sequence[Dict]) -> None:
    for item in results:
        name = os.path.basename(item["path"])
        if not item.get("ok"):
            print(f"{name}: NOT A PLUGIN")
            for check in item.get("checks", []):
                print(f"  {check['level'].upper():5} {check['message']}")
            continue
        plugin = item["plugin"]
        esl_info = item["esl"]
        header = plugin["header"]
        print(f"{name}")
        print(f"  masters: {len(plugin['masters'])}  records: {plugin['records']}  groups: {plugin['groups']}"
              f"  header: {header['version']}   flags: {header['flags']}")
        print(f"  own records: {plugin['own_records']}  max object ID: 0x{plugin['own_max_local_id']:X}"
              f"  duplicates: {plugin['duplicate_form_id_count']}")
        flagged = "flagged" if esl_info["flagged"] else "not flagged"
        print(f"  ESL: {flagged}, eligible={esl_info['eligible']}, headroom={esl_info['headroom']}"
              f" (max 0x{plugin['own_max_local_id']:X})")
        if item["pex"].get("scanned"):
            print(f"  PEX scan: {item['pex']['scanned']} file(s), {len(item['pex'].get('stale', []))} hit(s)")
        assets = item["assets"]
        if assets.get("bgsm") or assets.get("nif"):
            print(f"  assets: {assets['bgsm']} material(s), {assets['nif']} NIF(s), "
                  f"{assets['dds']} DDS, {len(assets['missing_textures'])} missing texture path(s)")
        for check in item["checks"]:
            print(f"  {check['level'].upper():5} {check['message']}")


def cmd_inspect(args) -> int:
    results = inspect_paths(args.paths, args.data or [], args.scan or [])
    if args.json:
        print(json.dumps({"schema": SCHEMA, "tool": TOOL, "results": results}, indent=2, sort_keys=True))
    else:
        _print_inspect_human(results)
    ok = all(item.get("ok") for item in results)
    if not ok:
        return 1
    if any(check["level"] == "error" for item in results for check in item.get("checks", [])):
        return 3
    return 0


def cmd_esl(args) -> int:
    result = inspect_plugin(args.plugin, args.data or [])
    if not result.get("ok"):
        print(json.dumps(result, indent=2, sort_keys=True))
        return 1
    esl_info = result["esl"]
    if args.json:
        print(json.dumps(esl_info, indent=2, sort_keys=True))
    else:
        print(f"{os.path.basename(args.plugin)}: flagged={esl_info['flagged']} eligible={esl_info['eligible']}"
              f" max={esl_info['max_new_object_id']} headroom={esl_info['headroom']}")
        for line in esl_info["blocking"]:
            print("  blocked: " + line)
        for line in esl_info["cautions"]:
            print("  caution: " + line)
    return 0 if esl_info["eligible"] else 3


def _backup_tree(source_dir: str, backup_root: str) -> Dict:
    manifest = build_manifest(source_dir)
    target = os.path.join(backup_root, manifest["content_hash"][:16])
    os.makedirs(target, exist_ok=True)
    copied = []
    for item in manifest["files"]:
        src = os.path.join(source_dir, *item["path"].split("/"))
        dst = os.path.join(target, *item["path"].split("/"))
        os.makedirs(os.path.dirname(dst) or target, exist_ok=True)
        with open(src, "rb") as fh:
            data = fh.read()
        with open(dst, "wb") as fh:
            fh.write(data)
        if _sha256_bytes(data) != item["sha256"]:
            raise OSError(f"backup verify failed for {item['path']}")
        copied.append(item)
    return {"dir": target, "files": copied, "content_hash": manifest["content_hash"]}


def cmd_merge(args) -> int:
    from . import main as mn

    if getattr(args, "rollback", None):
        result = rollback(args.rollback)
        if args.json:
            print(json.dumps(result, indent=2, sort_keys=True))
        else:
            print(f"{'OK' if result['ok'] else 'INCOMPLETE'} removed={len(result['removed'])} "
                  f"restored={len(result['restored'])} failed={len(result['failed'])}")
            for path in result["failed"]:
                print("  failed: " + path)
        return 0 if result["ok"] else 3

    folders = [os.path.abspath(folder) for folder in args.folders]
    for folder in folders:
        if not os.path.isdir(folder):
            print(f"not a folder: {folder}", file=sys.stderr)
            return 1

    esl_mode = args.esl

    def ask_esl(result) -> bool:
        if result.eligible:
            print(f"ESL eligible: max object ID 0x{result.max_new_object_id:X}, "
                  f"headroom {0xFFF - result.max_new_object_id}", file=sys.stderr)
        else:
            print("ESL not eligible: " + (result.reasons_blocking[0] if result.reasons_blocking else "unknown"),
                  file=sys.stderr)
        if esl_mode == "yes" and not result.eligible:
            print("--esl yes requested but the plugin is not eligible", file=sys.stderr)
            return False
        if esl_mode == "no":
            return False
        return bool(result.eligible)

    def log(message: str) -> None:
        if not args.quiet:
            print(message, file=sys.stderr)

    out_root = os.path.abspath(args.out)
    run = mn.run_merge(
        source_folders=folders,
        output_name=args.name,
        output_dir=out_root,
        ask_esl=ask_esl,
        log=log,
        master_search_folders=[os.path.abspath(p) for p in (args.master_folder or [])],
        pack_general_into_ba2=not args.loose,
        fix_cubemaps=not args.no_cubemap_fix,
        rename_map_import_path=args.rename_map,
        consumed_plugin_rename_maps=args.consumed_map or [],
        preserve_base_formids=args.preserve_base_formids,
        pack_loose=args.pack_loose,
        pack_textures=args.pack_textures,
        exclude_assets=args.exclude or [],
        drop_masters=args.drop_master or [],
        max_texture_size=args.max_texture,
        skip_assets=args.skip_assets,
        drop_orphan_facegen_voice=args.drop_orphan_facegen_voice,
        own_start=args.own_start,
        fill_free_ids=args.fill_free_ids,
        plan_only=bool(getattr(args, "dry_run", False)),
    )

    if not run.ok:
        print(run.error, file=sys.stderr)
        return 2

    if getattr(args, "dry_run", False):
        report = {
            "ok": True,
            "dry_run": True,
            "plan": run.plan,
            "sources": inspect_paths(folders, [os.path.abspath(p) for p in (args.master_folder or [])], folders),
        }
        if args.json:
            print(json.dumps(report, indent=2, sort_keys=True))
        else:
            plan = run.plan or {}
            print(f"dry run: {args.name}")
            for source in plan.get("sources", []):
                print(f"  source {source['filename']}: {source['records']} own record(s), "
                      f"max object ID {source['own_max_local_id']}")
            print(f"  merged own records: {plan.get('merged_own_records')}  remaps: {plan.get('remap_count')}")
            print(f"  ESL eligible={plan.get('esl_eligible')} max={plan.get('esl_max_new_object_id')}")
            print(f"  new IDs below 0x800: {plan.get('new_ids_below_0x800')}  above 0xFFF: {plan.get('new_ids_above_0xFFF')}")
            for item in report["sources"]:
                for check in item.get("checks", []):
                    if check["level"] in ("warn", "error"):
                        print(f"  {check['level'].upper():5} {os.path.basename(item['path'])}: {check['message']}")
        return 0 if run.plan else 2

    manifest = None
    if not args.no_manifest:
        package_dir = os.path.dirname(run.plugin_path)
        backup = None
        if getattr(args, "backup", False) and os.path.isdir(package_dir) and _walk_files(package_dir):
            try:
                backup = _backup_tree(package_dir, os.path.join(out_root, ".mergenasty_backup", args.name))
                log(f"pre-merge backup written to {backup['dir']}")
            except OSError as exc:
                print(f"backup failed: {exc}", file=sys.stderr)
                return 2
        manifest = build_manifest(package_dir, ["_pm_", "\\.zip$"])
        manifest_path = os.path.join(package_dir, args.name + MANIFEST_SUFFIX)
        if backup:
            manifest["backup"] = backup
        with open(manifest_path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(manifest, fh, indent=2, sort_keys=True)
            fh.write("\n")
        manifest["manifest_path"] = manifest_path
    summary = {
        "ok": True,
        "output_dir": run.output_dir,
        "plugin_path": run.plugin_path,
        "zip_path": run.zip_path,
        "esl_eligible": bool(run.esl_result and run.esl_result.eligible),
        "esl_applied": run.esl_applied,
        "manifest": manifest,
    }
    if run.esl_result is not None:
        summary["esl_max_object_id"] = f"0x{run.esl_result.max_new_object_id:X}"
        summary["esl_blocking"] = list(run.esl_result.reasons_blocking)
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
    else:
        print(f"wrote {run.plugin_path}")
        if run.zip_path:
            print(f"wrote {run.zip_path}")
        print(f"ESL eligible={summary['esl_eligible']} applied={summary['esl_applied']}")
        if manifest:
            print(f"manifest {manifest['manifest_path']} content_hash={manifest['content_hash']}")
    if args.esl == "yes" and run.esl_result is not None and not run.esl_result.eligible:
        return 3
    return 0


def cmd_manifest(args) -> int:
    if args.manifest_command == "create":
        if not os.path.isdir(args.root):
            print(f"not a folder: {args.root}", file=sys.stderr)
            return 1
        out_path = args.out or os.path.join(os.path.abspath(args.root),
                                            os.path.basename(os.path.abspath(args.root)) + MANIFEST_SUFFIX)
        manifest = write_manifest(args.root, out_path, args.exclude or [])
        payload = {
            "ok": True,
            "manifest_path": os.path.abspath(out_path),
            "file_count": manifest["file_count"],
            "total_bytes": manifest["total_bytes"],
            "content_hash": manifest["content_hash"],
        }
        print(json.dumps(payload, indent=2, sort_keys=True) if args.json else
              f"{payload['manifest_path']} {payload['file_count']} file(s) {payload['total_bytes']} B "
              f"content_hash={payload['content_hash']}")
        return 0
    result = verify_manifest(args.manifest, args.root, args.strict)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(f"{'OK' if result['ok'] else 'MISMATCH'} {result['root']} checked={result['checked']}")
        for label in ("missing", "changed", "extra"):
            for path in result[label]:
                print(f"  {label}: {path}")
        print(f"content_hash {result['content_hash']} recomputed {result['content_hash_recomputed']}")
    return 0 if result["ok"] else 3


def cmd_rollback(args) -> int:
    result = rollback(args.manifest, args.root, args.force, getattr(args, "dry_run", False))
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    elif result.get("dry_run"):
        print(f"DRY-RUN would_remove={len(result['would_remove'])} "
              f"would_restore={len(result['would_restore'])} missing={len(result['skipped_missing'])}")
        for path in result["would_remove"]:
            print("  remove: " + path)
        for path in result["would_restore"]:
            print("  restore: " + path)
    else:
        print(f"{'OK' if result['ok'] else 'INCOMPLETE'} removed={len(result['removed'])} "
              f"missing={len(result['skipped_missing'])} failed={len(result['failed'])} "
              f"pruned_folders={result['folders_pruned']}")
        for path in result["failed"]:
            print("  failed: " + path)
    return 0 if result["ok"] else 3


def _verify_plugin_file(path: str, data_folders: Sequence[str]) -> Dict:
    result = inspect_plugin(path, data_folders)
    errors = [check["message"] for check in result.get("checks", []) if check["level"] == "error"]
    warns = [check["message"] for check in result.get("checks", []) if check["level"] == "warn"]
    return {"ok": result.get("ok") and not errors, "errors": errors, "warnings": warns}


def _verify_ba2_file(path: str) -> Dict:
    try:
        with open(path, "rb") as fh:
            data = fh.read()
        version, atype = ba2_archive.archive_type_and_version(data)
    except Exception as exc:
        return {"ok": False, "errors": [f"{os.path.basename(path)}: {exc}"], "warnings": []}
    try:
        files = ba2_archive.read_archive(data)
    except Exception as exc:
        return {"ok": False, "errors": [f"{os.path.basename(path)}: unreadable entry table: {exc}"], "warnings": []}
    errors = []
    warns = []
    names = [item.name for item in files]
    if len(names) != len(set(name.lower() for name in names)):
        errors.append(f"{os.path.basename(path)}: duplicate entry names")
    if version != 1:
        warns.append(f"{os.path.basename(path)}: archive version {version}, not 1")
    if any(len(item.data) == 0 for item in files):
        warns.append(f"{os.path.basename(path)}: contains zero-byte entries")
    return {
        "ok": not errors,
        "version": version,
        "type": atype.decode("cp1252", "replace") if isinstance(atype, bytes) else str(atype),
        "entries": len(files),
        "total_bytes": sum(len(item.data) for item in files),
        "errors": errors,
        "warnings": warns,
    }


def cmd_verify(args) -> int:
    if not os.path.isdir(args.folder):
        print(f"not a folder: {args.folder}", file=sys.stderr)
        return 1
    report: Dict = {"folder": os.path.abspath(args.folder), "ok": True, "plugins": [], "ba2": [], "manifest": None}
    if args.manifest:
        manifest_result = verify_manifest(args.manifest, args.folder, strict=False)
        report["manifest"] = manifest_result
        if not manifest_result["ok"]:
            report["ok"] = False
    for dirpath, dirnames, filenames in os.walk(args.folder):
        dirnames.sort()
        for fn in sorted(filenames):
            full = os.path.join(dirpath, fn)
            low = fn.lower()
            if low.endswith(PLUGIN_EXTS):
                item = _verify_plugin_file(full, args.data or [])
                item["path"] = full
                report["plugins"].append(item)
                if not item["ok"]:
                    report["ok"] = False
            elif low.endswith(".ba2"):
                item = _verify_ba2_file(full)
                item["path"] = full
                report["ba2"].append(item)
                if not item["ok"]:
                    report["ok"] = False
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"{'OK' if report['ok'] else 'FAILED'} {report['folder']}")
        for item in report["plugins"]:
            print(f"  plugin {os.path.basename(item['path'])}: {'ok' if item['ok'] else 'failed'}")
            for line in item["errors"] + item["warnings"]:
                print(f"    {line}")
        for item in report["ba2"]:
            print(f"  ba2 {os.path.basename(item['path'])}: v{item.get('version')} "
                  f"{item.get('entries')} entries {'ok' if item['ok'] else 'failed'}")
            for line in item["errors"] + item["warnings"]:
                print(f"    {line}")
        if report["manifest"]:
            print(f"  manifest: {'ok' if report['manifest']['ok'] else 'mismatch'}")
    return 0 if report["ok"] else 3


def cmd_resolve_masters(args) -> int:
    try:
        nodes = masters_mod.collect_plugins(args.target)
    except (OSError, ValueError) as exc:
        payload = {"ok": False, "errors": [str(exc)]}
        print(json.dumps(payload, indent=2, sort_keys=True) if args.json else f"error: {exc}",
              file=sys.stderr)
        return 1
    baseline = tuple(args.baseline) if args.baseline else masters_mod.VANILLA_MASTERS
    report = masters_mod.resolve(nodes, baseline)
    payload = report.as_dict()
    payload["ok"] = report.ok
    if args.emit_graph:
        text = (masters_mod.to_mermaid(report)
                if args.emit_graph.lower().endswith((".mmd", ".mermaid", ".md"))
                else masters_mod.to_dot(report))
        target = os.path.abspath(args.emit_graph)
        os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        payload["graph_path"] = target
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print("sorted order: " + (", ".join(report.sorted_order) or "(none)"))
        for item in report.missing_masters:
            print(f"missing master: {item.master} (needed by {item.plugin})")
        for cycle in report.cycles:
            print("cycle: " + " -> ".join(cycle.path))
        for item in report.order_violations:
            print(f"order violation: {item.plugin} loads before {item.master}")
        print(f"plugins={len(report.sorted_order)} ok={report.ok}")
    if args.fail_on_cycle and (report.cycles or report.missing_masters):
        return 1
    return 0


def cmd_prove_formids(args) -> int:
    reserved = []
    for value in args.reserved or []:
        reserved.append(int(value, 0))
    try:
        result = z3_proof.prove_file(args.manifest, reserved, not args.no_z3)
    except (OSError, ValueError) as exc:
        payload = {"status": "UNSUPPORTED", "errors": [str(exc)], "exit_code": 1}
        print(json.dumps(payload, indent=2, sort_keys=True) if args.json else f"error: {exc}",
              file=sys.stderr)
        return 1
    payload = result.as_dict()
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"{result.status} {result.checked_count} remap(s) engine={result.engine} "
              f"z3={result.z3_status}")
        for collision in result.collisions:
            print(f"  collision {collision['new_formid']} ({collision['reason']})")
            for member in collision["members"]:
                print(f"    {member['source_plugin']} {member['old_formid']} {member['editor_id']}")
        for violation in result.violations:
            print(f"  violation {violation['new_formid']} ({violation['reason']})")
    return result.exit_code


def cmd_tui(args) -> int:
    return tui_mod.run(args.manifest, args.section, args.query, width=args.width)


def _ui_action_runner(manifest_path: str):
    def run(command: str) -> Dict:
        if command == "gates":
            script = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__)))), "tools", "run_gates.py")
            completed = subprocess.run(
                [sys.executable, script, "--path", os.path.dirname(os.path.dirname(script)),
                 "--manifest", manifest_path, "--json", "--skip-xedit"],
                capture_output=True, text=True)
            try:
                payload = json.loads(completed.stdout)
            except ValueError:
                payload = {"ok": False, "errors": [completed.stderr[-800:]]}
            payload["exit_code"] = completed.returncode
            return payload
        if command == "rollback":
            result = rollback(manifest_path, force=False, dry_run=False)
            result["exit_code"] = 0 if result.get("ok") else 1
            return result
        return {"ok": False, "errors": ["unknown command: %s" % command], "exit_code": 1}
    return run


def cmd_ui(args) -> int:
    if args.dry_run:
        state = ui_mod.build_state(args.manifest, args.plugins, args.allow_actions)
        payload = {
            "ok": state["ok"],
            "manifest_path": state["manifest_path"],
            "esl": state.get("esl", {}),
            "allow_actions": state["allow_actions"],
            "url": "http://%s:%d/" % (args.host, args.port),
        }
        print(json.dumps(payload, indent=2, sort_keys=True) if args.json else
              f"would serve {payload['url']} manifest_ok={payload['ok']} actions={payload['allow_actions']}")
        return 0 if state["ok"] else 1
    runner = _ui_action_runner(args.manifest) if args.allow_actions else None
    return ui_mod.serve(args.manifest, args.plugins, args.allow_actions, args.host,
                        args.port, not args.no_open, runner)


def cmd_delta(args) -> int:
    if args.delta_command == "make":
        result = delta_mod.make_delta(args.old, args.new, args.out)
    else:
        result = delta_mod.apply_delta(args.old, args.patch, args.out, args.sha256)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print("%s %s" % (result.get("status"), result.get("reason", result.get("out_path", ""))))
    return 0 if result.get("status") in ("OK", "SKIP") else 1


def dry_run_summary(manifest_path: str, as_json: bool = False) -> int:
    from . import manifest as merge_manifest
    target = os.path.abspath(manifest_path)
    try:
        data = merge_manifest.load_manifest(target)
    except (OSError, ValueError) as exc:
        payload = {"ok": False, "manifest": target,
                   "errors": list(getattr(exc, "errors", [str(exc)])), "writes": 0}
        print(json.dumps(payload, indent=2, sort_keys=True) if as_json else
              "INVALID %s" % target)
        return 1
    esl = data.get("esl_validation", {}) or {}
    remaps = data.get("formid_remaps", []) or []
    targets = []
    for item in remaps:
        try:
            targets.append(int(str(item.get("new_formid", "0")), 16))
        except ValueError:
            targets.append(-1)
    outside = [value for value in targets if not (0x800 <= value <= 0xFFF)]
    payload = {
        "ok": not outside and not esl.get("out_of_bounds_formids"),
        "manifest": target,
        "merge_id": data.get("merge_id", ""),
        "output_plugin": (data.get("output_plugin") or {}).get("filename", ""),
        "remaps": len(remaps),
        "new_record_count": int(esl.get("new_record_count", 0)),
        "esl_eligible": bool(esl.get("eligible")),
        "esl_flag_applied": bool(esl.get("flag_applied")),
        "out_of_bounds_formids": ["0x%08X" % value for value in outside],
        "writes": 0,
    }
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print("DRY-RUN %s remaps=%d esl=%s writes=0" % (
            payload["output_plugin"], payload["remaps"],
            "ok" if payload["ok"] else "blocked"))
    return 0 if payload["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    from . import __version__
    parser = argparse.ArgumentParser(prog="mergenasty", description="Scriptable MERGEnasty front end.")
    parser.add_argument("--version", "-V", action="version",
                        version="MERGEnasty %s" % __version__)
    sub = parser.add_subparsers(dest="command", required=True)

    inspect_parser = sub.add_parser("inspect", help="audit plugins, PEX files and assets without writing anything")
    inspect_parser.add_argument("paths", nargs="+")
    inspect_parser.add_argument("--data", action="append", default=[], help="folder that holds master plugins")
    inspect_parser.add_argument("--scan", action="append", default=[], help="folder to scan for .pex hardcoded FormIDs")
    inspect_parser.add_argument("--json", action="store_true")
    inspect_parser.set_defaults(func=cmd_inspect)

    esl_parser = sub.add_parser("esl", help="print the ESL eligibility of one plugin")
    esl_parser.add_argument("plugin")
    esl_parser.add_argument("--data", action="append", default=[])
    esl_parser.add_argument("--json", action="store_true")
    esl_parser.set_defaults(func=cmd_esl)

    merge_parser = sub.add_parser("merge", help="run a merge without prompts")
    merge_parser.add_argument("folders", nargs="+")
    merge_parser.add_argument("--name", required=True)
    merge_parser.add_argument("--out", required=True)
    merge_parser.add_argument("--esl", choices=["auto", "yes", "no"], default="no")
    merge_parser.add_argument("--master-folder", action="append", default=[])
    merge_parser.add_argument("--rename-map")
    merge_parser.add_argument("--consumed-map", action="append", default=[])
    merge_parser.add_argument("--exclude", action="append", default=[])
    merge_parser.add_argument("--drop-master", action="append", default=[])
    merge_parser.add_argument("--own-start", type=lambda value: int(value, 0), default=0x800)
    merge_parser.add_argument("--max-texture", type=int)
    merge_parser.add_argument("--loose", action="store_true", help="do not build a Main.ba2")
    merge_parser.add_argument("--pack-loose", action="store_true")
    merge_parser.add_argument("--pack-textures", action="store_true")
    merge_parser.add_argument("--skip-assets", action="store_true")
    merge_parser.add_argument("--no-cubemap-fix", action="store_true")
    merge_parser.add_argument("--preserve-base-formids", action="store_true")
    merge_parser.add_argument("--fill-free-ids", action="store_true")
    merge_parser.add_argument("--drop-orphan-facegen-voice", action="store_true")
    merge_parser.add_argument("--no-manifest", action="store_true")
    merge_parser.add_argument("--quiet", action="store_true")
    merge_parser.add_argument("--json", action="store_true")
    merge_parser.set_defaults(func=cmd_merge)

    manifest_parser = sub.add_parser("manifest", help="create or verify a deterministic SHA-256 manifest")
    manifest_sub = manifest_parser.add_subparsers(dest="manifest_command", required=True)
    create_parser = manifest_sub.add_parser("create")
    create_parser.add_argument("root")
    create_parser.add_argument("--out")
    create_parser.add_argument("--exclude", action="append", default=[])
    create_parser.add_argument("--json", action="store_true")
    create_parser.set_defaults(func=cmd_manifest)
    verify_parser = manifest_sub.add_parser("verify")
    verify_parser.add_argument("manifest")
    verify_parser.add_argument("--root")
    verify_parser.add_argument("--strict", action="store_true")
    verify_parser.add_argument("--json", action="store_true")
    verify_parser.set_defaults(func=cmd_manifest)

    rollback_parser = sub.add_parser("rollback", help="delete the files recorded in a manifest")
    rollback_parser.add_argument("manifest")
    rollback_parser.add_argument("--root")
    rollback_parser.add_argument("--force", action="store_true")
    rollback_parser.add_argument("--dry-run", action="store_true")
    rollback_parser.add_argument("--json", action="store_true")
    rollback_parser.set_defaults(func=cmd_rollback)

    verify_parser2 = sub.add_parser("verify", help="validate a built output folder (plugins, BA2, manifest)")
    verify_parser2.add_argument("folder")
    verify_parser2.add_argument("--manifest")
    verify_parser2.add_argument("--data", action="append", default=[])
    verify_parser2.add_argument("--json", action="store_true")
    verify_parser2.set_defaults(func=cmd_verify)

    resolve_parser = sub.add_parser("resolve-masters",
                                    help="build the master dependency graph and deterministic load order")
    resolve_parser.add_argument("target")
    resolve_parser.add_argument("--baseline", action="append", default=[])
    resolve_parser.add_argument("--emit-graph")
    resolve_parser.add_argument("--fail-on-cycle", action="store_true")
    resolve_parser.add_argument("--json", action="store_true")
    resolve_parser.set_defaults(func=cmd_resolve_masters)

    prove_parser = sub.add_parser("prove-formids",
                                  help="prove FormID distinctness and ESL bounds for a manifest")
    prove_parser.add_argument("manifest")
    prove_parser.add_argument("--reserved", action="append", default=[])
    prove_parser.add_argument("--no-z3", action="store_true")
    prove_parser.add_argument("--json", action="store_true")
    prove_parser.set_defaults(func=cmd_prove_formids)

    tui_parser = sub.add_parser("tui", help="render a merge manifest in the read-only conflict explorer")
    tui_parser.add_argument("manifest")
    tui_parser.add_argument("--section", default="all")
    tui_parser.add_argument("--query", default="")
    tui_parser.add_argument("--width", type=int, default=120)
    tui_parser.set_defaults(func=cmd_tui)

    ui_parser = sub.add_parser("ui", help="serve the local read-only merge dashboard")
    ui_parser.add_argument("--manifest", required=True)
    ui_parser.add_argument("--plugins")
    ui_parser.add_argument("--host", default="127.0.0.1")
    ui_parser.add_argument("--port", type=int, default=ui_mod.DEFAULT_PORT)
    ui_parser.add_argument("--allow-actions", action="store_true")
    ui_parser.add_argument("--no-open", action="store_true")
    ui_parser.add_argument("--dry-run", action="store_true")
    ui_parser.add_argument("--json", action="store_true")
    ui_parser.set_defaults(func=cmd_ui)

    delta_parser = sub.add_parser("delta", help="create or apply binary delta patches")
    delta_sub = delta_parser.add_subparsers(dest="delta_command", required=True)
    delta_make = delta_sub.add_parser("make")
    delta_make.add_argument("old")
    delta_make.add_argument("new")
    delta_make.add_argument("--out", required=True)
    delta_make.add_argument("--json", action="store_true")
    delta_make.set_defaults(func=cmd_delta)
    delta_apply = delta_sub.add_parser("apply")
    delta_apply.add_argument("old")
    delta_apply.add_argument("patch")
    delta_apply.add_argument("--out", required=True)
    delta_apply.add_argument("--sha256")
    delta_apply.add_argument("--json", action="store_true")
    delta_apply.set_defaults(func=cmd_delta)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
