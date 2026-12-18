"""
Regression tests for struct sub-field delta merging (fieldmap.STRUCT_FIELD_
LAYOUTS + merge.py's _resolve_struct_fields), added after independently
verifying NPC_'s ACBS struct layout against two separate FO4 modding
projects (Wrye Bash 3.15's records.py and Mutagen's Npc.xml -- see
fieldmap.py's comment for the exact cross-check; no code copied from
either).

Before this, MERGEnasty's delta merge treated ACBS as one opaque 20-byte
blob: two sources changing two DIFFERENT fields packed inside that same
subrecord (one retunes an NPC's disposition, another changes its calc-max
level) would have been a genuine field conflict at the subrecord level --
only the last-loaded source's ENTIRE ACBS would survive, silently losing
the other source's edit even though the two didn't actually touch the same
bytes. This is exactly the class of thing Wrye Bash's Actors.ACBS importer
tag exists for, and MERGEnasty already researched (see README's "Smash
Patch" section) that reaching inside verified structs like this is worth
doing where the byte layout is solid.
"""
import sys

sys.path.insert(0, ".")

import os
import shutil
import struct
import tempfile

from mergenasty.esp.binary import Group, Plugin, Record, Subrecord, load_plugin, save_plugin
from mergenasty.esp.merge import MergeEngine


def make_header(masters):
    subs = [Subrecord(b"HEDR", struct.pack("<fII", 1.0, 10, 0x800))]
    subs.append(Subrecord(b"CNAM", b"tester\x00"))
    for m in masters:
        subs.append(Subrecord(b"MAST", m.encode() + b"\x00"))
        subs.append(Subrecord(b"DATA", struct.pack("<Q", 0)))
    return Record(b"TES4", 0x1, 0, 0, 0, 0, subs)


def rec(rtype, form_id, subs):
    return Record(rtype, 0, form_id, 0, 44, 0, subs)


NPC_FORMID = 0x00002222


def acbs(flags=0, xp_value_offset=0, level_offset=1, calc_min_level=1,
         calc_max_level=10, disposition_base=0, template_flags=0,
         bleedout_override=0, unknown1=b"\x00\x00") -> bytes:
    return struct.pack("<IhhHHhHh", flags, xp_value_offset, level_offset,
                        calc_min_level, calc_max_level, disposition_base,
                        template_flags, bleedout_override) + unknown1


BASELINE_ACBS = acbs()


def make_baseline_master_folder(extra_records=()):
    tmp = tempfile.mkdtemp()
    npc = rec(b"NPC_", NPC_FORMID, [Subrecord(b"EDID", b"VanillaNpc\x00"), Subrecord(b"ACBS", BASELINE_ACBS)])
    plugin = Plugin(header=make_header([]), masters=[],
                     top_groups=[Group(b"NPC_", 0, 0, 0, 0, [npc, *extra_records])], filename="Fallout4.esm")
    with open(os.path.join(tmp, "Fallout4.esm"), "wb") as f:
        f.write(save_plugin(plugin))
    return tmp


def _build_source(filename, acbs_bytes):
    masters = ["Fallout4.esm"]
    npc = rec(b"NPC_", NPC_FORMID, [Subrecord(b"EDID", b"VanillaNpc\x00"), Subrecord(b"ACBS", acbs_bytes)])
    plugin = Plugin(header=make_header(masters), masters=masters,
                     top_groups=[Group(b"NPC_", 0, 0, 0, 0, [npc])], filename=filename)
    return load_plugin(save_plugin(plugin), filename=filename)


def _npc_record(plugin):
    for r in plugin.iter_records():
        if r.type == b"NPC_":
            return r
    raise AssertionError("no NPC_ record in merged output")


def test_different_acbs_fields_both_survive():
    master_dir = make_baseline_master_folder()
    try:
        a_acbs = acbs(disposition_base=50)
        b_acbs = acbs(calc_max_level=25)
        plugin_a = _build_source("ModA.esp", a_acbs)
        plugin_b = _build_source("ModB.esp", b_acbs)

        engine = MergeEngine("Merged.esp", master_search_folders=[master_dir])
        merged = engine.merge([("ModA.esp", plugin_a), ("ModB.esp", plugin_b)])
        npc = _npc_record(merged)
        result = npc.find(b"ACBS")

        expected = acbs(disposition_base=50, calc_max_level=25)
        assert result == expected, (
            f"expected both mods' distinct ACBS field edits combined, got {result!r} "
            f"(expected {expected!r})"
        )
        assert engine.report.delta_merges, "expected a delta-merge report entry"
        assert not engine.report.delta_merge_field_conflicts, "no field was actually contested here"
        print("OK: two sources changing different fields packed inside the same ACBS struct both survive")
    finally:
        shutil.rmtree(master_dir)


def test_same_acbs_field_changed_differently_is_flagged():
    master_dir = make_baseline_master_folder()
    try:
        a_acbs = acbs(disposition_base=50)
        b_acbs = acbs(disposition_base=70)
        plugin_a = _build_source("ModA.esp", a_acbs)
        plugin_b = _build_source("ModB.esp", b_acbs)

        engine = MergeEngine("Merged.esp", master_search_folders=[master_dir])
        merged = engine.merge([("ModA.esp", plugin_a), ("ModB.esp", plugin_b)])
        npc = _npc_record(merged)
        result = npc.find(b"ACBS")

        assert result == acbs(disposition_base=70), "last-loaded source's value wins for a genuinely conflicting field"
        assert engine.report.delta_merge_field_conflicts, "expected the same-field-different-edits conflict to be flagged"
        conflict_text = engine.report.delta_merge_field_conflicts[0]
        assert "ACBS.disposition_base" in conflict_text, f"conflict should name the specific field: {conflict_text}"
        assert "ModB.esp" in conflict_text and conflict_text.endswith("kept ModB.esp's version."), (
            f"conflict message must correctly name the LAST-LOADED source as the one kept, not just "
            f"alphabetically-last: {conflict_text}"
        )
        print("OK: two sources changing the SAME ACBS field differently is flagged, correctly naming the kept source:",
              conflict_text)
    finally:
        shutil.rmtree(master_dir)


def test_unrecognized_acbs_length_falls_back_to_whole_subrecord():
    tmp = tempfile.mkdtemp()
    try:
        weird_baseline = b"\x00" * 24
        npc = rec(b"NPC_", NPC_FORMID, [Subrecord(b"EDID", b"VanillaNpc\x00"), Subrecord(b"ACBS", weird_baseline)])
        plugin = Plugin(header=make_header([]), masters=[],
                         top_groups=[Group(b"NPC_", 0, 0, 0, 0, [npc])], filename="Fallout4.esm")
        with open(os.path.join(tmp, "Fallout4.esm"), "wb") as f:
            f.write(save_plugin(plugin))

        masters = ["Fallout4.esm"]
        a_bytes = b"\x01" * 24
        b_bytes = b"\x02" * 24
        npc_a = rec(b"NPC_", NPC_FORMID, [Subrecord(b"EDID", b"VanillaNpc\x00"), Subrecord(b"ACBS", a_bytes)])
        npc_b = rec(b"NPC_", NPC_FORMID, [Subrecord(b"EDID", b"VanillaNpc\x00"), Subrecord(b"ACBS", b_bytes)])
        plugin_a = Plugin(header=make_header(masters), masters=masters,
                           top_groups=[Group(b"NPC_", 0, 0, 0, 0, [npc_a])], filename="ModA.esp")
        plugin_b = Plugin(header=make_header(masters), masters=masters,
                           top_groups=[Group(b"NPC_", 0, 0, 0, 0, [npc_b])], filename="ModB.esp")
        plugin_a = load_plugin(save_plugin(plugin_a), filename="ModA.esp")
        plugin_b = load_plugin(save_plugin(plugin_b), filename="ModB.esp")

        engine = MergeEngine("Merged.esp", master_search_folders=[tmp])
        merged = engine.merge([("ModA.esp", plugin_a), ("ModB.esp", plugin_b)])
        npc = _npc_record(merged)
        result = npc.find(b"ACBS")
        assert result == b_bytes, f"a non-standard-length ACBS must fall back to whole-subrecord last-wins, got {result!r}"
        assert any("ACBS subrecord" in c for c in engine.report.delta_merge_field_conflicts), (
            "expected the ordinary whole-subrecord conflict report, not a field-level one, for a "
            "length that doesn't match the verified struct layout"
        )
        print("OK: a non-standard-length ACBS safely falls back to whole-subrecord handling instead of misreading fields")
    finally:
        shutil.rmtree(tmp)


def main():
    test_different_acbs_fields_both_survive()
    test_same_acbs_field_changed_differently_is_flagged()
    test_unrecognized_acbs_length_falls_back_to_whole_subrecord()
    print("\nALL ACBS STRUCT-MERGE TESTS PASSED")


if __name__ == "__main__":
    main()
