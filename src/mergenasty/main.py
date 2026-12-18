"""
MERGEnasty core orchestrator -- ties together plugin loading, merging, the
ESL eligibility check, asset merging, and final packaging. Both the GUI and
the console front-end call into this module; neither one re-implements any
of the actual logic.
"""
from __future__ import annotations

import os
import struct
import traceback
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from . import seq
from .esp import esl, renamemap
from .esp.binary import load_plugin, save_plugin, Subrecord
from .esp.merge import MergeEngine, MergeReport
from .assets import merge_assets, write_package, AssetMergeReport, PACKABLE_LOOSE_THRESHOLD, PluginPathRemapper

MAX_BA2_SIZE = 4095 * 1024 * 1024


@dataclass
class RunResult:
    ok: bool
    output_dir: str = ""
    zip_path: str = ""
    plugin_path: str = ""
    merge_report: Optional[MergeReport] = None
    asset_report: Optional[AssetMergeReport] = None
    esl_result: Optional[esl.EslCheckResult] = None
    esl_applied: bool = False
    error: str = ""
    warnings_text: str = ""
    plan: Optional[dict] = None


def _find_plugins_in_folder(folder: str) -> List[str]:
    return [os.path.join(folder, fn) for fn in sorted(os.listdir(folder))
            if fn.lower().endswith((".esp", ".esm", ".esl"))]


def _count_records_and_groups(plugin) -> int:
    """HEDR's record count in FO4 plugins counts every record plus every
    GRUP (checked on DLCRobot.esm, DLCCoast.esm and DLCworkshop01.esm,
    whose HEDR equals records + groups exactly)."""
    from .esp.binary import Group

    def walk(nodes):
        total = 0
        for node in nodes:
            total += 1
            if isinstance(node, Group):
                total += walk(node.children)
        return total

    return walk(plugin.top_groups)

def run_merge(
    source_folders: List[str],
    output_name: str,
    output_dir: str,
    ask_esl: Callable[[esl.EslCheckResult], bool],
    log: Callable[[str], None] = lambda s: None,
    master_search_folders: Optional[List[str]] = None,
    pack_general_into_ba2: bool = True,
    fix_cubemaps: bool = True,
    rename_map_import_path: Optional[str] = None,
    consumed_plugin_rename_maps: Optional[List[str]] = None,
    preserve_base_formids: bool = False,
    pack_loose: bool = False,
    pack_textures: bool = False,
    exclude_assets: Optional[List[str]] = None,
    plugin_postprocess: Optional[Callable] = None,
    drop_masters: Optional[List[str]] = None,
    max_texture_size: Optional[int] = None,
    skip_assets: bool = False,
    drop_orphan_facegen_voice: bool = False,
    own_start: int = 0x800,
    fill_free_ids: bool = False,
    plan_only: bool = False,
) -> RunResult:
    """master_search_folders is optional and off by default (None/empty):
    a list of folders (typically the Fallout 4 Data folder, and/or any
    other location a relevant master .esm/.esp lives) MERGEnasty may read
    -- never merge in as a source -- to look up a conflicting record's
    ORIGINAL version, so it can keep two sources' edits to *different*
    fields of the same overridden record instead of the last-loaded
    source's edit winning outright (see esp/masters.py and
    MergeEngine._delta_merge_record). Without it, conflict resolution is
    unchanged from before this existed: last-loaded source wins, disclosed
    in the report.

    pack_general_into_ba2 (default True, matching every previous
    MERGEnasty release): whether non-texture assets that arrived
    pre-packed in a source mod's own .ba2 get repacked into
    "<name> - Main.ba2" (the original, still-default behavior) or
    extracted and left loose next to the plugin instead. Only affects
    that pre-packed content -- assets that arrived loose in a source
    folder always stay loose either way, so this never changes the
    output for a source with no .ba2 at all. Textures are unaffected
    either way -- see assets.py's module docstring for why those always
    stay loose.

    fix_cubemaps (default True): re-encode any loose cubemap DDS texture
    to Fallout 4's required format (128x128, mipmapped, uncompressed,
    cubemap flags) via the bundled texconv.exe before packaging -- see
    assets._fix_cubemaps_if_needed. A cubemap saved in the wrong format is
    a well-known source of textures that randomly fail to reflect
    in-game; this catches it automatically rather than requiring a
    separate "Fix Cubemaps" pass. Turning it off just skips the check --
    nothing about the merge itself depends on it.

    rename_map_import_path (optional, off by default): path to a
    "<name>_rename_map.json" file written by an EARLIER merge of this same
    (or an extended) source set -- see esp/renamemap.py. Loading it seeds
    this run's FormID assignment so a record already seen in that earlier
    run gets the identical new local_id again, keeping an already-shipped
    downstream patch (built against the earlier merged output) pointed at
    the right records after a re-merge (e.g. adding one more patch to the
    same job later). Every merge run -- with or without this -- always
    writes its OWN "<output_name>_rename_map.json" next to the output, so
    the next chained run has something to import. This can't guarantee
    full FormID stability if the re-merge's own external master list
    changes (see the report's rename_map_status line when this is used).

    consumed_plugin_rename_maps (optional, off by default): paths to
    "<name>_rename_map.json" files written by OTHER, separate merge jobs
    in the same session -- for a DIFFERENT problem than
    rename_map_import_path: when one of THIS job's sources masters a
    plugin that was ITSELF one of another job's merge sources (so it no
    longer exists standalone, having been merged away). Without this,
    that reference stays pointed at a filename that will never load; with
    it, MERGEnasty redirects the reference to the record it became in
    whichever job consumed that plugin -- see esp/renamemap.py. Order
    doesn't matter; pass every sibling job's rename-map file from this
    session whose sources might have been mastered by this job's sources.

    preserve_base_formids (default False -- every prior MERGEnasty release's
    only behavior, "combine N mods into one brand-new plugin", is
    unaffected unless this is explicitly turned on): treats the FIRST
    source folder in source_folders as "the base plugin" and keeps every
    one of ITS OWN records at their exact original FormID instead of
    renumbering them like every other source. This is for "merge patches
    INTO an existing master" -- e.g. folding several small patches into
    your main plugin where other files (your own patches, third-party
    add-ons) already master it by filename and can't tolerate its FormIDs
    shifting. When this is on, name output_name the SAME as the base
    plugin's own filename (see the report's base_formids_preserved line)
    -- otherwise those existing references still won't find it, since
    this only keeps the FormIDs stable, not the filename they're found
    under."""
    output_name = output_name.lower()
    try:
        sources = []
        for folder in source_folders:
            plugins_here = _find_plugins_in_folder(folder)
            if not plugins_here:
                return RunResult(ok=False, error=f"No .esp/.esm/.esl found in: {folder}")
            if len(plugins_here) > 1:
                names = ", ".join(os.path.basename(p) for p in plugins_here)
                return RunResult(
                    ok=False,
                    error=(
                        f"This mod folder has more than one plugin in it, and MERGEnasty can only "
                        f"merge one plugin per folder:\n"
                        f"  {folder}\n  contains: {names}\n\n"
                        f"Put each of these plugins in its own mod folder (with whichever assets "
                        f"belong to it) and add them as separate sources, or remove the ones you "
                        f"don't want merged, then try again."
                    ),
                )
            plugin_path = plugins_here[0]
            log(f"Loading {os.path.basename(plugin_path)} ...")
            with open(plugin_path, "rb") as fh:
                data = fh.read()
            plugin = load_plugin(data, filename=os.path.basename(plugin_path))
            sources.append((os.path.basename(plugin_path), plugin))

        seen_names = {}
        for folder, (fn, _plugin) in zip(source_folders, sources):
            key = fn.strip().lower()
            if key in seen_names:
                return RunResult(
                    ok=False,
                    error=(
                        f"Two different mod folders both have a plugin named \"{fn}\":\n"
                        f"  - {seen_names[key]}\n  - {folder}\n\n"
                        f"MERGEnasty can't tell these apart internally (it tracks each mod's own "
                        f"new records by plugin filename), so merging them as-is would silently drop "
                        f"one of the two mods' new records. Rename one of the two plugin files to "
                        f"something unique and try again."
                    ),
                )
            seen_names[key] = folder

        rename_map_preload = None
        rename_map_meta = None
        if rename_map_import_path:
            try:
                if renamemap.is_zmerge_map(rename_map_import_path):
                    prev_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(rename_map_import_path))),
                                             output_name + ".esp")
                    prev_plugin = None
                    if os.path.isfile(prev_path):
                        with open(prev_path, "rb") as fh:
                            prev_plugin = load_plugin(fh.read(), filename=os.path.basename(prev_path))
                        log(f"Reserving every FormID used by the previous {os.path.basename(prev_path)}")
                    rename_map_preload, zstats = renamemap.load_zmerge_map(rename_map_import_path, sources, prev_plugin)
                    log(f"Loaded zMerge map: {os.path.basename(rename_map_import_path)} "
                        f"({zstats['renumbered']} renumbered, {zstats['kept']} kept at their original IDs)")
                    if prev_plugin is not None:
                        log(f"  checked against {os.path.basename(prev_path)}: {len(zstats['edid_corrected'])} record(s) re-matched by "
                            f"EditorID, {zstats['no_previous_match']} record(s) new in this version, "
                            f"{zstats['reserved_from_previous']} old ID(s) kept reserved")
                        for c in zstats["edid_corrected"]:
                            log("    " + c)
                    for missing in zstats["unmatched_sources"]:
                        log(f"  zMerge map lists {missing}, which isn't a source in this run (its IDs stay reserved)")
                else:
                    rename_map_preload, rename_map_meta = renamemap.load_rename_map(rename_map_import_path)
                    log(f"Loaded rename map: {os.path.basename(rename_map_import_path)}")
            except (OSError, ValueError, KeyError) as e:
                return RunResult(
                    ok=False,
                    error=(
                        f"Couldn't read the rename map \"{rename_map_import_path}\": {e}\n\n"
                        f"Either fix or remove this path and try again -- MERGEnasty won't guess at a "
                        f"rename map it can't confidently parse, since a bad guess here would misassign "
                        f"FormIDs across the whole merge."
                    ),
                )

        consumed_plugin_redirects = None
        if consumed_plugin_rename_maps:
            try:
                consumed_plugin_redirects = renamemap.load_consumed_redirects(consumed_plugin_rename_maps)
                log(f"Loaded {len(consumed_plugin_rename_maps)} sibling job rename map(s) for consumed-plugin redirects")
            except (OSError, ValueError, KeyError) as e:
                return RunResult(
                    ok=False,
                    error=(
                        f"Couldn't read one of the consumed-plugin rename maps: {e}\n\n"
                        f"Either fix or remove the bad path and try again -- MERGEnasty won't guess at a "
                        f"rename map it can't confidently parse, since a bad guess here would misassign "
                        f"FormIDs across the whole merge."
                    ),
                )

        if preserve_base_formids and sources[0][0].strip().lower() != (output_name + ".esp").lower():
            log(
                f"WARNING: the first source is \"{sources[0][0]}\" but the output will be named "
                f"\"{output_name}.esp\". FormIDs are kept stable, but anything that already masters "
                f"\"{sources[0][0]}\" by filename will not find the merged output under that name."
            )

        log(f"Merging {len(sources)} plugin(s) ...")
        engine = MergeEngine(output_name + ".esp", master_search_folders=master_search_folders,
                              rename_map_preload=rename_map_preload, rename_map_meta=rename_map_meta,
                              consumed_plugin_redirects=consumed_plugin_redirects,
                              preserve_base_formids=preserve_base_formids,
                              drop_masters=drop_masters,
                              own_start=own_start,
                              fill_free_ids=fill_free_ids)
        merged = engine.merge(sources)

        total_records = _count_records_and_groups(merged)
        new_next_id = (len(merged.masters) << 24) | (engine.allocator.max_assigned + 1)
        for i, s in enumerate(merged.header.subrecords):
            if s.code == b"HEDR":
                merged.header.subrecords[i] = Subrecord(
                    b"HEDR", struct.pack("<fII", 1.0, total_records, new_next_id)
                )
                break

        log("Checking ESL eligibility ...")
        esl_result = esl.check_eligibility(merged)
        esl_applied = False
        if esl_result.eligible:
            if ask_esl(esl_result):
                esl.apply_esl_flag(merged)
                esl_applied = True
                log("ESL flag applied.")
            else:
                log("ESL flag NOT applied (user declined).")
        else:
            log("Plugin does NOT qualify for the ESL flag:")
            for r in esl_result.reasons_blocking:
                log("  - " + r)
        if plugin_postprocess is not None:
            plugin_postprocess(merged, engine, log)
            total_records = _count_records_and_groups(merged)
            new_next_id = (len(merged.masters) << 24) | (engine.allocator.max_assigned + 1)
            for i, s in enumerate(merged.header.subrecords):
                if s.code == b"HEDR":
                    merged.header.subrecords[i] = Subrecord(b"HEDR", struct.pack("<fII", 1.0, total_records, new_next_id))
                    break

        from .esp.templatecounts import repair_template_counts
        template_count_repairs = repair_template_counts(merged)
        if template_count_repairs:
            log(f"Object-template combination counts synchronized: {len(template_count_repairs)}")
        plugin_bytes = save_plugin(merged)

        if plan_only:
            source_summary = []
            for fn, pl in sources:
                own = [r for r in pl.iter_records() if (r.form_id >> 24) == len(pl.masters)]
                source_summary.append({
                    "filename": fn,
                    "masters": list(pl.masters),
                    "records": len(own),
                    "own_max_local_id": f"0x{max((r.form_id & 0x00FFFFFF) for r in own):X}" if own else "0x0",
                })
            remap = [
                {"source": src, "old": f"0x{old:06X}", "new": f"0x{new:06X}"}
                for src, old, new in engine.allocator.items()
            ]
            remap.sort(key=lambda item: (item["source"], item["old"]))
            below_band = sum(1 for item in remap if int(item["new"], 16) < 0x800)
            above_limit = sum(1 for item in remap if int(item["new"], 16) > 0xFFF)
            plan = {
                "output_name": output_name,
                "sources": source_summary,
                "masters": list(merged.masters),
                "merged_records": sum(1 for _ in merged.iter_records()),
                "merged_own_records": sum(1 for r in merged.iter_records() if (r.form_id >> 24) == len(merged.masters)),
                "remap_count": len(remap),
                "remap": remap[:20000],
                "remap_truncated": len(remap) > 20000,
                "new_ids_below_0x800": below_band,
                "new_ids_above_0xFFF": above_limit,
                "esl_eligible": esl_result.eligible,
                "esl_blocking": list(esl_result.reasons_blocking),
                "esl_cautions": list(esl_result.cautions),
                "esl_max_new_object_id": f"0x{esl_result.max_new_object_id:X}",
                "plugin_sha256": __import__("hashlib").sha256(plugin_bytes).hexdigest(),
            }
            return RunResult(ok=True, output_dir=output_dir, plugin_path="", esl_result=esl_result,
                             esl_applied=False, plan=plan)

        log("Merging assets (BA2 archives + loose files) ...")
        fragment_rename_maps = None
        plugin_maps = {fn: {} for fn, _pl in sources}
        by_norm = {fn.strip().lower(): fn for fn, _pl in sources}
        for src_norm, old_local, new_local in engine.allocator.items():
            fn = by_norm.get(src_norm)
            if fn is not None:
                plugin_maps[fn][old_local] = new_local
        remapper = PluginPathRemapper(plugin_maps, output_name + ".esp", drop_orphans=drop_orphan_facegen_voice)
        seq_bytes = seq.build_seq_bytes(merged)
        seq_quest_count = len(seq_bytes) // 4 if seq_bytes else 0
        main_ba2, loose, asset_report = merge_assets(
            [] if skip_assets else source_folders, output_name, fragment_rename_maps=fragment_rename_maps,
            pack_general_into_ba2=pack_general_into_ba2, fix_cubemaps=fix_cubemaps,
            pack_loose=pack_loose, pack_textures=pack_textures, exclude_assets=exclude_assets,
            plugin_path_remapper=remapper, max_texture_size=max_texture_size,
            extra_general={f"seq\\{output_name}.seq": seq_bytes} if seq_bytes else None,
        )

        log("Writing package ...")
        os.makedirs(output_dir, exist_ok=True)
        zip_path = write_package(output_dir, output_name, plugin_bytes, main_ba2, loose,
                                 textures_ba2=asset_report.textures_ba2)
        plugin_out_path = os.path.join(output_dir, output_name, f"{output_name}.esp")

        rename_map_path = os.path.join(output_dir, output_name, f"{output_name}_rename_map.json")
        renamemap.write_rename_map(rename_map_path, engine.allocator, output_name + ".esp", engine.master_table.masters)

        report_lines = []
        report_lines += engine.report.summary_lines()
        report_lines.append("")
        report_lines.append(f"ESL eligible: {esl_result.eligible}"
                             + (" (applied)" if esl_applied else " (not applied)" if esl_result.eligible else ""))
        for c in esl_result.cautions:
            report_lines.append("Caution: " + c)
        for r in esl_result.reasons_blocking:
            report_lines.append("Blocked: " + r)
        report_lines.append("")
        report_lines.append(f"Assets: {len(asset_report.ba2_general_sources)} general archive(s), "
                             f"{len(asset_report.ba2_texture_sources)} texture archive(s), "
                             f"{asset_report.loose_file_count} loose file(s)")
        if asset_report.main_ba2_size:
            report_lines.append(
                f"Merged Main.ba2: {asset_report.main_ba2_size / (1024 * 1024):.1f} MB "
                f"(written as archive version 1 -- the same widely-compatible, 'downgraded' format the "
                f"community's BA2 Archive Version Patcher exists to produce; MERGEnasty never writes the "
                f"newer version 7/8 next-gen-update header, so there's nothing to separately downgrade)"
            )
            if asset_report.main_ba2_size >= MAX_BA2_SIZE:
                report_lines.append(
                    f"!! Merged Main.ba2 is at or over the {MAX_BA2_SIZE / (1024 * 1024):.0f} MB engine limit "
                    f"for a single archive -- Fallout 4 will fail to load it as-is. You'll need to split the "
                    f"source mods into more than one merge, or pack part of this output as loose files instead."
                )
        elif asset_report.general_kept_loose_bytes:
            report_lines.append(
                f"Assets packed loose by request: {asset_report.general_kept_loose_bytes / (1024 * 1024):.1f} MB "
                f"of general (non-texture) assets left loose next to the plugin instead of packed into a "
                f"Main.ba2 (pack_general_into_ba2=False)."
            )
        if asset_report.textures_ba2:
            report_lines.append(
                f"Packed {asset_report.textures_ba2_count} texture(s) into \"{output_name} - Textures.ba2\" "
                f"(DX10, archive version 1, {len(asset_report.textures_ba2) / (1024 * 1024):.1f} MB).")
        if asset_report.loose_packed_count:
            report_lines.append(f"Packed {asset_report.loose_packed_count} loose general asset(s) into Main.ba2 (pack_loose).")
        for e in asset_report.pack_errors:
            report_lines.append("!! " + e)
        if asset_report.cubemaps_fixed:
            report_lines.append(
                f"Fixed {len(asset_report.cubemaps_fixed)} cubemap texture(s) to Fallout 4's required format "
                f"(128x128, mipmapped, uncompressed, cubemap flags) -- a cubemap saved in the wrong format is "
                f"a well-known cause of reflections randomly failing in-game:"
            )
            for c in asset_report.cubemaps_fixed:
                report_lines.append("   - " + c)
        if asset_report.cubemap_fix_unavailable:
            report_lines.append(
                "!! Found one or more cubemap textures but could NOT run the automatic fix (texconv.exe "
                "wasn't found/runnable) -- these were carried through UNCHANGED. If reflections look wrong "
                "in-game, run the community 'Fix Cubemaps' tool against this output, or reinstall MERGEnasty "
                "so the bundled texconv.exe is present."
            )
        if seq_quest_count:
            report_lines.append(
                f"Packed seq\\{output_name}.seq into Main.ba2 for {seq_quest_count} Start-Game-Enabled quest(s) "
                f"(needed for those quests to initialize correctly on a new game -- Creation Kit "
                f"normally generates this automatically; MERGEnasty does it here since CK isn't involved)."
            )
        if asset_report.fragment_files_renamed:
            report_lines.append(
                f"Renamed {len(asset_report.fragment_files_renamed)} script fragment file(s) to match "
                f"their record's new FormID (Creation Kit names a quest/scene/dialogue fragment's compiled "
                f".pex after the record's FormID; since merging renumbers every source's own records, the "
                f"fragment file has to be renamed to match or the attached script stops being found):"
            )
            for c in asset_report.fragment_files_renamed:
                report_lines.append("   - " + c)
        if asset_report.facegen_remapped or asset_report.voice_remapped:
            report_lines.append(
                f"FaceGen/voice moved to {output_name}.esp folders and renamed to the merged FormIDs: "
                f"{len(asset_report.facegen_remapped)} FaceGen file(s), {asset_report.voice_remapped} voice file(s), "
                f"{asset_report.facegen_nif_paths_rewritten} tint path(s) rewritten inside FaceGen NIFs."
            )
            for c in asset_report.facegen_remapped:
                report_lines.append("   - " + c)
        if asset_report.textures_downscaled:
            report_lines.append(f"Downscaled {len(asset_report.textures_downscaled)} texture(s) to {max_texture_size} max:")
            for c in asset_report.textures_downscaled:
                report_lines.append("   - " + c)
        if asset_report.downscale_failed:
            report_lines.append("!! Could not downscale (kept full size): " + ", ".join(asset_report.downscale_failed))
        if asset_report.plugin_path_unmatched:
            report_lines.append("")
            report_lines.append(
                f"FACEGEN/VOICE FILES WITH NO MATCHING RECORD -- REVIEW RECOMMENDED ({len(asset_report.plugin_path_unmatched)}). "
                f"Moved to the merged plugin's folder but their FormID wasn't found among the merged records, so the "
                f"filename was kept as-is:"
            )
            for c in asset_report.plugin_path_unmatched:
                report_lines.append("   - " + c)
        if asset_report.plugin_path_dropped:
            report_lines.append(
                f"Left out {len(asset_report.plugin_path_dropped)} FaceGen/voice file(s) whose NPC or dialogue record "
                f"isn't in this merge (orphans, e.g. from a reduced plugin):")
            for c in asset_report.plugin_path_dropped:
                report_lines.append("   - " + c)
        if asset_report.nif_rewrite_errors:
            report_lines.append("")
            report_lines.append("!! FaceGen NIFs whose tint paths could NOT be rewritten (kept unchanged; will render purple):")
            for c in asset_report.nif_rewrite_errors:
                report_lines.append("   - " + c)
        if asset_report.f4se_dlls:
            report_lines.append(f"F4SE plugin DLLs carried over as-is: {', '.join(asset_report.f4se_dlls)}")
        if asset_report.scripts_possibly_stale:
            report_lines.append("")
            report_lines.append(
                f"POSSIBLE STALE REFERENCE IN {len(asset_report.scripts_possibly_stale)} COMPILED SCRIPT(S) -- "
                f"REVIEW RECOMMENDED (MERGEnasty does not recompile scripts -- see below):"
            )
            for c in asset_report.scripts_possibly_stale:
                report_lines.append("   - " + c)
        if engine.report.cell_worldspace_labels:
            report_lines.append("")
            report_lines.append(
                f"This merge carries CELL/WORLDSPACE content ({', '.join(engine.report.cell_worldspace_labels)}). "
                f"MERGEnasty doesn't generate or repair Precombined meshes/PreVis (that's Creation Kit geometry "
                f"processing, entirely outside a plugin's binary data) -- if any merged source touches a "
                f"heavily-precombined vanilla/DLC area (Sanctuary, Diamond City, etc.), check for invalidated "
                f"precombines/previs with PJM's Precombine-Previs Patching Scripts (or a CK regen) before calling "
                f"this merge done. A source that only edits non-cell records is unaffected."
            )
        if asset_report.unpacked_general_bytes >= PACKABLE_LOOSE_THRESHOLD:
            mb = asset_report.unpacked_general_bytes / (1024 * 1024)
            report_lines.append(
                f"Note: {mb:.0f} MB of loose meshes/sounds/scripts/materials from your source mods "
                f"were carried over loose rather than packed into Main.ba2 (MERGEnasty always carries "
                f"loose files through as-is rather than repacking them, so nothing is at risk -- this "
                f"is just a size/load-time note, not a warning). That's enough that it would cross your "
                f"own \"worth packing\" threshold if it were a single mod folder."
            )
        if asset_report.overwritten_collisions:
            report_lines.append(f"!! Asset filename collisions (last source won): {len(asset_report.overwritten_collisions)}")
            for c in asset_report.overwritten_collisions:
                report_lines.append("   - " + c)
        report_lines.append(
            f"Wrote {output_name}_rename_map.json (this run's own FormID-assignment history) -- pass its "
            f"path as rename_map_import_path next time you re-merge this same source set (e.g. after "
            f"adding one more patch) to keep this run's FormIDs stable for anything already built "
            f"against this output."
        )
        if engine.report.rename_map_status:
            report_lines.append(engine.report.rename_map_status)
        if engine.report.base_formids_preserved:
            report_lines.append("")
            report_lines.append(engine.report.base_formids_preserved)
        if engine.report.consumed_plugin_redirects_used:
            report_lines.append("")
            report_lines.append(
                f"CONSUMED-PLUGIN REFERENCES REDIRECTED ({len(engine.report.consumed_plugin_redirects_used)}) -- "
                f"these sources referenced a plugin that another merge job in this session consumed; "
                f"MERGEnasty pointed them at that job's output instead:"
            )
            for c in engine.report.consumed_plugin_redirects_used:
                report_lines.append("   - " + c)
        if engine.report.delta_merges:
            report_lines.append("")
            report_lines.append(
                f"SMASH PATCH -- field-level merges kept both sources' edits instead of one overriding "
                f"the other: {len(engine.report.delta_merges)}"
            )
            for c in engine.report.delta_merges:
                report_lines.append("   - " + c)
        if engine.report.delta_merge_field_conflicts:
            report_lines.append("")
            report_lines.append("SAME FIELD CHANGED DIFFERENTLY BY MULTIPLE SOURCES -- REVIEW RECOMMENDED:")
            for c in engine.report.delta_merge_field_conflicts:
                report_lines.append("   - " + c)
        if engine.report.conflicts_overridden:
            report_lines.append("")
            report_lines.append("WHOLE-RECORD OVERRIDES (last-selected plugin's version kept):")
            for c in engine.report.conflicts_overridden:
                report_lines.append("   - " + c)
        if engine.report.delta_merge_no_baseline:
            report_lines.append("")
            report_lines.append(
                f"Could not delta-merge {len(engine.report.delta_merge_no_baseline)} conflicting record(s) "
                f"(baseline master not found in the search folder(s) given) -- used ordinary last-loaded-wins "
                f"instead, same as if no master search folder had been given:"
            )
            for c in engine.report.delta_merge_no_baseline:
                report_lines.append("   - " + c)
        if engine.report.cell_children_spliced:
            report_lines.append("")
            report_lines.append("CELLS SPLICED REFERENCE-BY-REFERENCE (several plugins placed/edited objects in the same cell):")
            for c in engine.report.cell_children_spliced:
                report_lines.append("   - " + c)
        if engine.report.structural_conflicts:
            report_lines.append("")
            report_lines.append("CELL/WORLDSPACE CONFLICTS -- REVIEW RECOMMENDED:")
            for c in engine.report.structural_conflicts:
                report_lines.append("   - " + c)
        if engine.report.possible_stale_refs:
            report_lines.append("")
            report_lines.append("POSSIBLE UNRESOLVED REFERENCES -- REVIEW RECOMMENDED:")
            for c in engine.report.possible_stale_refs:
                report_lines.append("   - " + c)
        if engine.report.vmad_fragments_unverified:
            report_lines.append("")
            report_lines.append(f"VMAD script fragment trailers left untouched on {len(set(engine.report.vmad_fragments_unverified))} record(s) "
                                 f"(record-type-specific fragment data -- verify with xEdit if these use scripted quest/scene fragments "
                                 f"that reference other records in the merge):")
            for c in sorted(set(engine.report.vmad_fragments_unverified)):
                report_lines.append("   - " + c)

        warnings_text = "\n".join(report_lines)
        with open(os.path.join(output_dir, output_name, f"{output_name}_MERGEnasty_report.txt"), "w", encoding="utf-8") as fh:
            fh.write(warnings_text + "\n")

        return RunResult(
            ok=True, output_dir=os.path.join(output_dir, output_name), zip_path=zip_path,
            plugin_path=plugin_out_path, merge_report=engine.report, asset_report=asset_report,
            esl_result=esl_result, esl_applied=esl_applied, warnings_text=warnings_text,
        )
    except Exception as e:
        return RunResult(ok=False, error=f"{e}\n\n{traceback.format_exc()}")
