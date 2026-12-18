"""
Regression tests for preserve_base_formids (bug #5 in the PALADIN
comparison report, priority #1 fix): "merge patches INTO an existing
master" needs the base plugin's own FormIDs to come out byte-for-byte
identical to its original file, not renumbered like every other source --
otherwise anything that already masters that base plugin by filename (the
user's own downstream patches, third-party add-ons) breaks the moment the
merge ships.

When MergeEngine(preserve_base_formids=True) is used, sources[0] is treated
as the base: every record IT owns keeps its exact original FormID (index
byte AND local_id), and any reference to one of those records -- whether
from the base's own data or from another merged source overriding/
referencing it -- resolves to that same preserved FormID. Every other
source's own new records are still renumbered exactly as before.

The second test below is a separate but closely related correctness check
found during self-review while implementing this: an ordinary (non-base)
own record's self-index is read dynamically as the CURRENT external-master
count at the moment it's first assigned, which is only safe if every
external master a source could ever reference (including a consumed-plugin
redirect's target, added lazily) is already known BEFORE Pass 1 starts.
"""
import sys

sys.path.insert(0, ".")

import json
import os
import struct
import tempfile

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


def test_base_plugins_own_formids_are_preserved():
    base_masters = ["Fallout4.esm"]
    item_a = rec(b"MISC", (1 << 24) | 0x000800, [edid("ItemA")])
    item_b = rec(b"MISC", (1 << 24) | 0x000801, [edid("ItemB")])
    base_plugin = make_plugin(base_masters, [Group(b"MISC", 0, 0, 0, 0, [item_a, item_b])], "Base.esp")

    patch_masters = ["Fallout4.esm", "Base.esp", "DLCRobot.esm"]
    patch_item = rec(b"MISC", (3 << 24) | 0x000900, [edid("PatchItem")])
    cnto_data = struct.pack("<Ii", (1 << 24) | 0x000800, 2)
    cont_rec = rec(b"CONT", (3 << 24) | 0x000901,
                   [edid("PatchContainer"), Subrecord(b"CNTO", cnto_data)])
    patch_plugin = make_plugin(
        patch_masters,
        [Group(b"MISC", 0, 0, 0, 0, [patch_item]), Group(b"CONT", 0, 0, 0, 0, [cont_rec])],
        "Patch.esp",
    )

    engine = MergeEngine("Base.esp", preserve_base_formids=True)
    merged = engine.merge([("Base.esp", base_plugin), ("Patch.esp", patch_plugin)])

    item_a_out = next(r for r in merged.iter_records() if r.find(b"EDID") == b"ItemA\x00")
    item_b_out = next(r for r in merged.iter_records() if r.find(b"EDID") == b"ItemB\x00")
    assert item_a_out.form_id == (2 << 24) | 0x000800, (
        f"Base.esp's own record must keep its local_id and use the merged file's self-index: expected 02000800, got {item_a_out.form_id:08X}"
    )
    assert item_b_out.form_id == (2 << 24) | 0x000801, (
        f"same for the base's second record: expected 02000801, got {item_b_out.form_id:08X}"
    )

    norm_masters = [m.lower() for m in merged.masters]
    assert norm_masters == ["fallout4.esm", "dlcrobot.esm"], (
        f"Base.esp must not appear as an external master (it's merged, not referenced) and DLCRobot.esm "
        f"must be picked up: {merged.masters}"
    )
    patch_item_out = next(r for r in merged.iter_records() if r.find(b"EDID") == b"PatchItem\x00")
    assert patch_item_out.form_id >> 24 == 2, (
        f"Patch.esp's own new record must use the FULL final master count (2) as its self-index, "
        f"unaffected by the base's fixed self-index: got index {patch_item_out.form_id >> 24}"
    )

    cont_out = next(r for r in merged.iter_records() if r.type == b"CONT")
    cnto_bytes = cont_out.find(b"CNTO")
    (patched_item_id, count) = struct.unpack("<Ii", cnto_bytes)
    assert patched_item_id == item_a_out.form_id == (2 << 24) | 0x000800, (
        f"a reference to a preserved base record must resolve to its preserved FormID: "
        f"expected {item_a_out.form_id:08X}, got {patched_item_id:08X}"
    )
    assert count == 2

    assert engine.report.base_formids_preserved is not None
    assert "Base.esp" in engine.report.base_formids_preserved
    assert "2 record" in engine.report.base_formids_preserved
    print("OK: base plugin's own FormIDs are preserved exactly, unaffected by new masters or renumbered patches")
    print("   ", engine.report.base_formids_preserved)


def test_own_self_index_not_understated_by_a_lazy_redirect_target():
    masters_a = ["Fallout4.esm"]
    consumed_item = rec(b"MISC", (1 << 24) | 0x000800, [edid("ConsumedItem")])
    plugin_consumed = make_plugin(masters_a, [Group(b"MISC", 0, 0, 0, 0, [consumed_item])], "Consumed.esp")
    engine_a = MergeEngine("JobA.esp")
    engine_a.merge([("Consumed.esp", plugin_consumed)])
    export_a = engine_a.rename_map_export_data()

    with tempfile.TemporaryDirectory() as d:
        path_a = os.path.join(d, "JobA_rename_map.json")
        with open(path_a, "w", encoding="utf-8") as fh:
            json.dump(export_a, fh)
        redirects = renamemap.load_consumed_redirects([path_a])

        masters_b = ["Fallout4.esm", "Consumed.esp"]
        plain_item = rec(b"MISC", (2 << 24) | 0x000900, [edid("PlainItem")])
        cnto_data = struct.pack("<Ii", (1 << 24) | 0x000800, 1)
        cont_rec = rec(b"CONT", (2 << 24) | 0x000901,
                       [edid("DependentContainer"), Subrecord(b"CNTO", cnto_data)])
        plugin_dependent = make_plugin(
            masters_b,
            [Group(b"MISC", 0, 0, 0, 0, [plain_item]), Group(b"CONT", 0, 0, 0, 0, [cont_rec])],
            "Dependent.esp",
        )

        engine_b = MergeEngine("JobB.esp", consumed_plugin_redirects=redirects)
        merged_b = engine_b.merge([("Dependent.esp", plugin_dependent)])

    norm_masters = [m.lower() for m in merged_b.masters]
    assert norm_masters == ["fallout4.esm", "joba.esp"], (
        f"JobA.esp (the redirect target) must be pre-seeded, and Consumed.esp must never appear: {merged_b.masters}"
    )
    expected_self_idx = len(norm_masters)
    plain_item_out = next(r for r in merged_b.iter_records() if r.find(b"EDID") == b"PlainItem\x00")
    cont_out = next(r for r in merged_b.iter_records() if r.type == b"CONT")
    assert plain_item_out.form_id >> 24 == expected_self_idx, (
        f"the record processed BEFORE the redirect could otherwise have fired must still get the correct, "
        f"final self-index ({expected_self_idx}), not an understated one: "
        f"got {plain_item_out.form_id >> 24} (form_id {plain_item_out.form_id:08X})"
    )
    assert cont_out.form_id >> 24 == expected_self_idx, (
        f"the container record itself must also get the correct final self-index: got {cont_out.form_id >> 24}"
    )
    print("OK: a consumed-plugin redirect target is pre-seeded upfront, so no own record's self-index "
          "is understated regardless of processing order")


def main():
    test_base_plugins_own_formids_are_preserved()
    test_own_self_index_not_understated_by_a_lazy_redirect_target()
    print("\nALL PRESERVE-BASE-FORMIDS TESTS PASSED")


if __name__ == "__main__":
    main()
