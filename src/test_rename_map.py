"""
Regression tests for the chained-merge rename-map export/import (bug #6 in
the PALADIN comparison report: MERGEnasty ran one merge at a time with no
persisted state connecting sequential merge runs of "the same" source set,
so a downstream patch built against one run's merged output could break if
the job was ever re-merged -- e.g. after adding one more patch -- and the
allocator happened to hand out different local_ids the second time).

esp/renamemap.py lets a merge export the (source, old_local_id) ->
new_local_id table it used, and a LATER merge import it back in as a
preload so any record seen before gets the identical new local_id again.
These tests verify: the export/import round-trip actually keeps a record's
FormID stable across two separate MergeEngine runs, and that
rename_map_status honestly reports whether full stability held (it can't,
if the external master list itself changed between runs).
"""
import sys

sys.path.insert(0, ".")

import struct

from mergenasty.esp.binary import Group, Plugin, Record, Subrecord, load_plugin, save_plugin
from mergenasty.esp.merge import MergeEngine
from mergenasty.esp import renamemap


def make_header(masters):
    subs = [Subrecord(b"HEDR", struct.pack("<fII", 1.0, 10, 0x800))]
    subs.append(Subrecord(b"CNAM", b"tester\x00"))
    for m in masters:
        subs.append(Subrecord(b"MAST", m.encode() + b"\x00"))
        subs.append(Subrecord(b"DATA", struct.pack("<Q", 0)))
    return Record(b"TES4", 0x1, 0, 0, 0, 0, subs)


def rec(rtype, form_id, subs):
    return Record(rtype, 0, form_id, 0, 44, 0, subs)


def edid(text):
    return Subrecord(b"EDID", text.encode() + b"\x00")


def make_plugin(masters, top_groups, filename):
    plugin = Plugin(header=make_header(masters), masters=masters, top_groups=top_groups, filename=filename)
    return load_plugin(save_plugin(plugin), filename=filename)


def test_rename_map_keeps_formids_stable_across_a_rerun():
    masters = ["Fallout4.esm"]
    misc_a = rec(b"MISC", 0x01000900, [edid("ItemA")])
    plugin_a = make_plugin(masters, [Group(b"MISC", 0, 0, 0, 0, [misc_a])], "ModA.esp")
    misc_b = rec(b"MISC", 0x01000900, [edid("ItemB")])
    plugin_b = make_plugin(masters, [Group(b"MISC", 0, 0, 0, 0, [misc_b])], "ModB.esp")

    engine1 = MergeEngine("Merged.esp")
    merged1 = engine1.merge([("ModA.esp", plugin_a), ("ModB.esp", plugin_b)])
    item_a_1 = next(r for r in merged1.iter_records() if r.find(b"EDID") == b"ItemA\x00")
    item_b_1 = next(r for r in merged1.iter_records() if r.find(b"EDID") == b"ItemB\x00")
    export = engine1.rename_map_export_data()
    assert export["format"] == renamemap.FORMAT_TAG
    assert export["external_masters"] == ["Fallout4.esm"]

    import json
    import tempfile
    import os
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "Merged_rename_map.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(export, fh)
        preload, meta = renamemap.load_rename_map(path)

    misc_a2 = rec(b"MISC", 0x01000900, [edid("ItemA")])
    plugin_a2 = make_plugin(masters, [Group(b"MISC", 0, 0, 0, 0, [misc_a2])], "ModA.esp")
    misc_b2 = rec(b"MISC", 0x01000900, [edid("ItemB")])
    plugin_b2 = make_plugin(masters, [Group(b"MISC", 0, 0, 0, 0, [misc_b2])], "ModB.esp")

    engine2 = MergeEngine("Merged.esp", rename_map_preload=preload, rename_map_meta=meta)
    merged2 = engine2.merge([("ModA.esp", plugin_a2), ("ModB.esp", plugin_b2)])
    item_a_2 = next(r for r in merged2.iter_records() if r.find(b"EDID") == b"ItemA\x00")
    item_b_2 = next(r for r in merged2.iter_records() if r.find(b"EDID") == b"ItemB\x00")

    assert item_a_2.form_id == item_a_1.form_id, (
        f"with the rename map preloaded, the same record from the same source must get the IDENTICAL "
        f"FormID across separate merge runs: run1={item_a_1.form_id:08X} run2={item_a_2.form_id:08X}"
    )
    assert item_b_2.form_id == item_b_1.form_id, (
        f"same for the second record: run1={item_b_1.form_id:08X} run2={item_b_2.form_id:08X}"
    )
    assert engine2.report.rename_map_status is not None
    assert "matches" in engine2.report.rename_map_status, (
        f"external master list is unchanged between the two runs, so this must report full stability: "
        f"{engine2.report.rename_map_status}"
    )
    print("OK: preloading a prior run's rename map keeps the same records' FormIDs identical across a re-merge")


def test_rename_map_status_flags_master_list_change():
    masters = ["Fallout4.esm"]
    misc_a = rec(b"MISC", 0x01000900, [edid("ItemA")])
    plugin_a = make_plugin(masters, [Group(b"MISC", 0, 0, 0, 0, [misc_a])], "ModA.esp")

    engine1 = MergeEngine("Merged.esp")
    engine1.merge([("ModA.esp", plugin_a)])
    export = engine1.rename_map_export_data()

    masters2 = ["Fallout4.esm", "DLCRobot.esm"]
    misc_a2 = rec(b"MISC", 0x01000900, [edid("ItemA")])
    plugin_a2 = make_plugin(masters, [Group(b"MISC", 0, 0, 0, 0, [misc_a2])], "ModA.esp")
    misc_c = rec(b"MISC", 0x02000001, [edid("ItemC")])
    plugin_c = make_plugin(masters2, [Group(b"MISC", 0, 0, 0, 0, [misc_c])], "ModC.esp")

    import json, tempfile, os
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "m.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(export, fh)
        preload, meta = renamemap.load_rename_map(path)

    engine2 = MergeEngine("Merged.esp", rename_map_preload=preload, rename_map_meta=meta)
    engine2.merge([("ModA.esp", plugin_a2), ("ModC.esp", plugin_c)])

    assert engine2.report.rename_map_status is not None
    assert "differs" in engine2.report.rename_map_status or "NOT guaranteed" in engine2.report.rename_map_status, (
        f"a changed external master list must be reported plainly, not silently implied as safe: "
        f"{engine2.report.rename_map_status}"
    )
    print("OK: rename_map_status honestly flags when the external master list changed between runs:")
    print("   ", engine2.report.rename_map_status)


def test_zmerge_map_keeps_fidcache_ids_when_editorids_were_renamed():
    import json
    import tempfile
    import os

    masters = ["Fallout4.esm"]
    source = make_plugin(masters, [Group(b"MISC", 0, 0, 0, 0, [rec(b"MISC", 0x01000010, [edid("Original")])])], "ModA.esp")
    previous = make_plugin(masters, [Group(b"MISC", 0, 0, 0, 0, [rec(b"MISC", 0x01000123, [edid("CleanedName")])])], "Merged.esp")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "map.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"ModA.esp": {"000010": "000123"}}, fh)
        with open(os.path.join(d, "fidCache.json"), "w", encoding="utf-8") as fh:
            json.dump({"ModA.esp": ["000123"]}, fh)
        preload, stats = renamemap.load_zmerge_map(path, [("ModA.esp", source)], previous)
    assert preload[("moda.esp", 0x10)] == 0x123
    assert ("__previous_output_reserved__", 0x123) not in preload
    assert stats["no_previous_match"] == 0
    print("OK: zMerge fidCache preserves a mapped ID after an EditorID-only post-merge rename")


def main():
    test_rename_map_keeps_formids_stable_across_a_rerun()
    test_rename_map_status_flags_master_list_change()
    test_zmerge_map_keeps_fidcache_ids_when_editorids_were_renamed()
    print("\nALL RENAME-MAP TESTS PASSED")


if __name__ == "__main__":
    main()
