"""
Regression test for cross-job "consumed plugin" redirects (bug #6's real
scenario, from the PALADIN comparison run 2 report): a merge job set can
run several SEPARATE merges (e.g. "Stuff of Legend" family into one
output, "Improved X" family into another), and a plugin merged away by
ONE job can still be listed as a master by a source in a DIFFERENT job in
the same set (e.g. "Power Armor to the People - Stuff of Legend.esp"
masters "Stuff of Legend - Far Harbor.esp", which was itself consumed by
an earlier job). Without this fix, that reference stays pointed at a
filename that will never load. esp/renamemap.load_consumed_redirects()
plus MergeEngine's consumed_plugin_redirects param fix this: a reference
to a consumed plugin's record gets transparently redirected to point at
whichever job's output actually holds that record now.

Note: this is a DIFFERENT feature from the rename_map_preload tested in
test_rename_map.py, which solves re-merging the SAME source set later, not
one job referencing another job's now-gone source.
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


def test_reference_to_a_consumed_plugin_is_redirected():
    masters_a = ["Fallout4.esm"]
    consumed_item_old_local = 0x000800
    consumed_item = rec(b"MISC", (1 << 24) | consumed_item_old_local, [edid("ConsumedItem")])
    plugin_consumed = make_plugin(masters_a, [Group(b"MISC", 0, 0, 0, 0, [consumed_item])], "Consumed.esp")

    engine_a = MergeEngine("JobA.esp")
    merged_a = engine_a.merge([("Consumed.esp", plugin_consumed)])
    item_out = next(r for r in merged_a.iter_records() if r.find(b"EDID") == b"ConsumedItem\x00")
    job_a_new_local = item_out.form_id & 0x00FFFFFF

    export_a = engine_a.rename_map_export_data()
    assert export_a["output_filename"] == "JobA.esp"

    with tempfile.TemporaryDirectory() as d:
        path_a = os.path.join(d, "JobA_rename_map.json")
        with open(path_a, "w", encoding="utf-8") as fh:
            json.dump(export_a, fh)

        masters_b = ["Fallout4.esm", "Consumed.esp"]
        cnto_data = struct.pack("<Ii", (1 << 24) | consumed_item_old_local, 5)
        cont_rec = rec(b"CONT", (len(masters_b) << 24) | 0x000900,
                       [edid("DependentContainer"), Subrecord(b"CNTO", cnto_data)])
        plugin_dependent = make_plugin(masters_b, [Group(b"CONT", 0, 0, 0, 0, [cont_rec])], "Dependent.esp")

        redirects = renamemap.load_consumed_redirects([path_a])
        assert ("consumed.esp", consumed_item_old_local) in redirects, (
            f"expected a redirect entry keyed by (consumed.esp, {consumed_item_old_local:06X}): {redirects}"
        )

        engine_b = MergeEngine("JobB.esp", consumed_plugin_redirects=redirects)
        merged_b = engine_b.merge([("Dependent.esp", plugin_dependent)])

    cont_out = next(r for r in merged_b.iter_records() if r.type == b"CONT")
    cnto_bytes = cont_out.find(b"CNTO")
    (patched_item_id, count) = struct.unpack("<Ii", cnto_bytes)

    norm_masters = [m.lower() for m in merged_b.masters]
    assert "joba.esp" in norm_masters, (
        f"the merged output must list JobA.esp as an external master (that's where the consumed record "
        f"now lives): {merged_b.masters}"
    )
    assert "consumed.esp" not in norm_masters, (
        f"Consumed.esp itself must NOT end up as a master -- it no longer exists standalone: {merged_b.masters}"
    )
    job_a_idx = norm_masters.index("joba.esp")
    expected_formid = (job_a_idx << 24) | job_a_new_local
    assert patched_item_id == expected_formid, (
        f"CNTO's Item FormID must be redirected to point at JobA.esp's own new local_id for this record "
        f"({job_a_new_local:06X} at master index {job_a_idx}): expected {expected_formid:08X}, "
        f"got {patched_item_id:08X}"
    )
    assert count == 5, "CNTO's Count field must be preserved unchanged"
    assert engine_b.report.consumed_plugin_redirects_used, "the redirect must be disclosed in the report"
    print("OK: a reference to a plugin consumed by another merge job is redirected to that job's output")
    print("   ", engine_b.report.consumed_plugin_redirects_used[0])


def main():
    test_reference_to_a_consumed_plugin_is_redirected()
    print("\nALL CONSUMED-PLUGIN REDIRECT TESTS PASSED")


if __name__ == "__main__":
    main()
