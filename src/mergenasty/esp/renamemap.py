"""
Rename-map export/import for chained merge runs.

Every merge renumbers each source's own records into the merged output's
FormID space (see formid.OwnRecordAllocator) -- necessary because each
source plugin picked its own "new records start here" range independently,
and those ranges collide once combined into one file. That renumbering is
deterministic *within* a single merge run (the first record from a given
source still gets 0x800, the next 0x801, and so on, in the order this tool
first encounters each one) but NOT guaranteed to repeat identically across
SEPARATE runs of the "same" job -- re-running a merge after adding one more
patch to the source list can walk records in a different order and hand
out different local_ids, even to records that were already present in the
earlier run.

That's fine for a one-shot merge, but breaks a "chained merge" workflow: if
you already shipped a hand-made patch that masters an earlier Merged.esp
(built by loading it in xEdit/Creation Kit and picking specific records),
that patch's own FormID references were baked in using the EARLIER run's
local_ids. Re-running the merge and getting different local_ids for the
same underlying records makes that patch point at the wrong record.

This module lets a merge export the (source, old_local_id) -> new_local_id
table it used, and lets a LATER merge of the same (or an extended) source
set import it back in as a preload (see formid.OwnRecordAllocator.preload),
so any record seen before is handed the IDENTICAL new_local_id again --
keeping already-shipped downstream patches valid across a re-merge,
PROVIDED nothing else about the merge job's external masters changed.

Be honest about what this can't fix: a record's own LOCAL id can be kept
stable, but the merged plugin's OWN self-index byte (the top byte of every
FormID it owns) depends on its TOTAL external master count at merge time --
if a re-merge introduces a new external master the earlier run never saw,
that index byte shifts for every owned record regardless of what this
module does, and any patch built against the earlier output breaks anyway.
merge.py checks for exactly this (comparing the loaded map's recorded
external master list against the current run's) and reports plainly
whether full FormID stability actually held.
"""
from __future__ import annotations

import json
import os
from typing import Dict, List, Tuple

FORMAT_TAG = "MERGEnasty-rename-map-v1"


def build_rename_map(allocator, output_filename: str, external_masters: List[str]) -> dict:
    """Builds the JSON-serializable rename-map structure for this merge
    run. `allocator` is the MergeEngine's OwnRecordAllocator after merge()
    has run (its internal map fully populated); `external_masters` is the
    merged output's own final master list (MergeEngine.master_table.masters)
    -- recorded so a later import can tell whether the external-master
    count/order matches (see the module docstring's honesty note)."""
    entries = []
    for source_norm, old_local_id, new_local_id in allocator.items():
        entries.append({
            "source": source_norm,
            "old_local_id": f"{old_local_id:06X}",
            "new_local_id": f"{new_local_id:06X}",
        })
    entries.sort(key=lambda e: (e["source"], e["old_local_id"]))
    return {
        "format": FORMAT_TAG,
        "output_filename": output_filename,
        "external_masters": list(external_masters),
        "entries": entries,
    }


def write_rename_map(path: str, allocator, output_filename: str, external_masters: List[str]) -> None:
    data = build_rename_map(allocator, output_filename, external_masters)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)


def load_consumed_redirects(paths: List[str]) -> Dict[Tuple[str, int], Tuple[str, int]]:
    """Reads one or more rename-map files from EARLIER, SEPARATE merge jobs
    in the same session (they don't need to share any sources with THIS
    job) and builds a redirect table:
    {(consumed_source_norm, old_local_id): (job_output_filename, new_local_id)}.

    Use this -- not load_rename_map -- when THIS job's own sources
    themselves master a plugin that was ITSELF one of another job's merge
    sources in the same job set, i.e. that plugin was consumed/merged away
    and no longer exists as a standalone file (e.g. "Power Armor to the
    People - Stuff of Legend.esp" masters "Stuff of Legend - Far
    Harbor.esp", but the latter was itself merged into a DIFFERENT output
    earlier in the same session). Without this, a reference to that
    now-gone plugin stays pointed at a filename that will never load,
    breaking the reference outright. With it, MergeEngine redirects any
    such reference to the correct record in whichever job actually
    consumed that plugin instead (see merge.py's _resolve_with_redirect) --
    keeping references across a session's separate, order-dependent merge
    jobs intact, not just re-runs of the identical job (that's
    load_rename_map's job, for the DIFFERENT problem of re-merging the
    exact same source set later)."""
    redirects: Dict[Tuple[str, int], Tuple[str, int]] = {}
    for path in paths:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        output_filename = data.get("output_filename")
        if not output_filename:
            continue
        for entry in data.get("entries", []):
            key = (entry["source"], int(entry["old_local_id"], 16))
            redirects[key] = (output_filename, int(entry["new_local_id"], 16))
    return redirects


def load_rename_map(path: str) -> Tuple[Dict[Tuple[str, int], int], dict]:
    """Returns (preload_map, raw_data). preload_map is
    {(source_norm, old_local_id): new_local_id}, ready for
    OwnRecordAllocator.preload(). raw_data is the parsed JSON as written by
    build_rename_map/write_rename_map, so the caller can compare
    external_masters against the current run's own master list and report
    plainly if they differ (see merge.py's rename_map_status)."""
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    preload: Dict[Tuple[str, int], int] = {}
    for entry in data.get("entries", []):
        key = (entry["source"], int(entry["old_local_id"], 16))
        preload[key] = int(entry["new_local_id"], 16)
    return preload, data


def is_zmerge_map(path: str) -> bool:
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or "format" in data or "entries" in data:
        return False
    return all(isinstance(v, dict) for v in data.values())


def _stem(name: str) -> str:
    n = name.strip().lower()
    for ext in (".esp", ".esm", ".esl"):
        if n.endswith(ext):
            return n[:-4]
    return n


def load_zmerge_map(path: str, sources, previous_plugin=None) -> Tuple[Dict[Tuple[str, int], int], dict]:
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    cache_path = os.path.join(os.path.dirname(os.path.abspath(path)), "fidCache.json")
    try:
        with open(cache_path, "r", encoding="utf-8") as fh:
            cache_data = json.load(fh)
    except (OSError, ValueError):
        cache_data = {}
    by_stem = {}
    for fn, plugin in sources:
        by_stem[_stem(fn)] = (fn.strip().lower(), plugin)
    preload: Dict[Tuple[str, int], int] = {}
    reserved: Dict[Tuple[str, int], int] = {}
    cache_by_stem = {_stem(name): {int(value, 16) for value in values}
                     for name, values in cache_data.items() if isinstance(values, list)}
    stats = {"renumbered": 0, "kept": 0, "unmatched_sources": [], "fid_cache_ids": sum(len(v) for v in cache_by_stem.values())}
    for zname, mapping in data.items():
        hit = by_stem.get(_stem(zname))
        if hit is None:
            stats["unmatched_sources"].append(zname)
            for old_hex, new_hex in mapping.items():
                reserved[("__zmerge_reserved__:" + zname.lower(), int(old_hex, 16))] = int(new_hex, 16)
            for local in cache_by_stem.get(_stem(zname), set()):
                reserved[("__zmerge_fidcache_reserved__:" + zname.lower(), local)] = local
            continue
        source_norm, plugin = hit
        explicit = {int(k, 16): int(v, 16) for k, v in mapping.items()}
        self_index = len(plugin.masters)
        for rec in plugin.iter_records():
            if rec.form_id >> 24 != self_index:
                continue
            old_local = rec.form_id & 0x00FFFFFF
            if old_local in explicit:
                preload[(source_norm, old_local)] = explicit[old_local]
                stats["renumbered"] += 1
            else:
                preload[(source_norm, old_local)] = old_local
                stats["kept"] += 1
    for fn, plugin in sources:
        if _stem(fn) in {_stem(z) for z in data}:
            continue
        stats.setdefault("new_sources", []).append(fn)
    stats["reserved_from_previous"] = 0
    stats["edid_corrected"] = []
    stats["no_previous_match"] = 0
    if previous_plugin is not None:
        prev_self = len(previous_plugin.masters)
        prev_by_local = {}
        prev_by_edid = {}
        for rec in previous_plugin.iter_records():
            if rec.form_id >> 24 != prev_self:
                continue
            prev_by_local[rec.form_id & 0x00FFFFFF] = rec
            e = rec.find(b"EDID")
            if e:
                prev_by_edid.setdefault((rec.type, e), []).append(rec.form_id & 0x00FFFFFF)
        claimed = {}
        for fn, plugin in sources:
            source_norm = fn.strip().lower()
            self_index = len(plugin.masters)
            for rec in plugin.iter_records():
                if rec.form_id >> 24 != self_index:
                    continue
                old_local = rec.form_id & 0x00FFFFFF
                key = (source_norm, old_local)
                e = rec.find(b"EDID")
                cur = preload.get(key)
                prev = prev_by_local.get(cur) if cur is not None else None
                cache_ids = cache_by_stem.get(_stem(fn), set())
                known_old_id = cur in cache_ids or old_local in explicit
                ok = prev is not None and prev.type == rec.type and (not e or prev.find(b"EDID") == e or known_old_id)
                if ok and cur not in claimed:
                    claimed[cur] = key
                    continue
                cands = prev_by_edid.get((rec.type, e), []) if e else []
                cands = [c for c in cands if c not in claimed]
                if len(cands) == 1:
                    preload[key] = cands[0]
                    claimed[cands[0]] = key
                    if cur != cands[0]:
                        stats["edid_corrected"].append(f"{fn} {rec.type.decode()} {e.rstrip(bytes(1)).decode('latin-1')}: {cur if cur is None else format(cur, '06X')} -> {cands[0]:06X}")
                else:
                    if key in preload:
                        del preload[key]
                    stats["no_previous_match"] += 1
        used = set(preload.values())
        for local in prev_by_local:
            if local not in used:
                preload[("__previous_output_reserved__", local)] = local
                used.add(local)
                stats["reserved_from_previous"] += 1
        for name, ids in cache_by_stem.items():
            for local in ids:
                if local not in used:
                    preload[("__zmerge_fidcache_reserved__:" + name, local)] = local
                    used.add(local)
                    stats["reserved_from_fid_cache"] = stats.get("reserved_from_fid_cache", 0) + 1
    else:
        used = set(preload.values())
        for key, local in reserved.items():
            if local not in used:
                preload[key] = local
                used.add(local)
        for name, ids in cache_by_stem.items():
            for local in ids:
                if local not in used:
                    preload[("__zmerge_fidcache_reserved__:" + name, local)] = local
                    used.add(local)
                    stats["reserved_from_fid_cache"] = stats.get("reserved_from_fid_cache", 0) + 1
    return preload, stats
