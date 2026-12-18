"""
Regression tests for delta (3-way, subrecord-level) merging -- the feature
added after looking at MaxMerge Ultimate's public feature list (its
standout difference from MERGEnasty's original conflict resolution): when
two merged sources override the *same* record but change *different*
fields, MERGEnasty used to keep only the last-loaded source's whole record
(disclosed in the report, but the other source's edit was gone). With a
master search folder configured, it now diffs each source's version against
the record's original definition (in Fallout4.esm or whichever master
defines it) and keeps both edits.

Without a master search folder configured (the default -- None), behavior
must be byte-for-byte identical to before this feature existed: this is
the single most important thing to verify, since every existing user of
MERGEnasty hasn't opted in.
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


BASELINE_DATA = struct.pack("<I", 10)
BASELINE_FULL = b"Old Name\x00"
FORM_ID = 0x00001234


def make_baseline_master_folder():
    tmp = tempfile.mkdtemp()
    weap = rec(b"WEAP", FORM_ID, [Subrecord(b"DATA", BASELINE_DATA), Subrecord(b"FULL", BASELINE_FULL)])
    plugin = Plugin(header=make_header([]), masters=[],
                     top_groups=[Group(b"WEAP", 0, 0, 0, 0, [weap])], filename="Fallout4.esm")
    with open(os.path.join(tmp, "Fallout4.esm"), "wb") as f:
        f.write(save_plugin(plugin))
    return tmp


def _sources_changing_different_fields():
    masters = ["Fallout4.esm"]
    weap_a = rec(b"WEAP", FORM_ID, [Subrecord(b"DATA", struct.pack("<I", 20)), Subrecord(b"FULL", BASELINE_FULL)])
    weap_b = rec(b"WEAP", FORM_ID, [Subrecord(b"DATA", BASELINE_DATA), Subrecord(b"FULL", b"New Name\x00")])
    plugin_a = Plugin(header=make_header(masters), masters=masters,
                       top_groups=[Group(b"WEAP", 0, 0, 0, 0, [weap_a])], filename="ModA.esp")
    plugin_b = Plugin(header=make_header(masters), masters=masters,
                       top_groups=[Group(b"WEAP", 0, 0, 0, 0, [weap_b])], filename="ModB.esp")
    plugin_a = load_plugin(save_plugin(plugin_a), filename="ModA.esp")
    plugin_b = load_plugin(save_plugin(plugin_b), filename="ModB.esp")
    return [("ModA.esp", plugin_a), ("ModB.esp", plugin_b)]


def _weap_record(plugin):
    for r in plugin.iter_records():
        if r.type == b"WEAP":
            return r
    raise AssertionError("no WEAP record in merged output")


def test_delta_merge_keeps_both_edits_when_baseline_available():
    master_dir = make_baseline_master_folder()
    try:
        sources = _sources_changing_different_fields()
        engine = MergeEngine("Merged.esp", master_search_folders=[master_dir])
        merged = engine.merge(sources)
        weap = _weap_record(merged)
        assert weap.find(b"DATA") == struct.pack("<I", 20), "ModA's damage change must survive"
        assert weap.find(b"FULL") == b"New Name\x00", "ModB's name change must survive"
        assert engine.report.delta_merges, "expected a delta-merge report entry"
        assert not engine.report.conflicts_overridden, "a successful delta merge must not also report a plain override"
        print("OK: delta merge keeps both sources' edits to different fields:", engine.report.delta_merges)
    finally:
        shutil.rmtree(master_dir)


def test_no_master_folder_is_unchanged_last_wins_behavior():
    sources = _sources_changing_different_fields()
    engine = MergeEngine("Merged.esp")
    merged = engine.merge(sources)
    weap = _weap_record(merged)
    assert weap.find(b"FULL") == b"New Name\x00"
    assert weap.find(b"DATA") == BASELINE_DATA, "without a baseline, ModA's DATA edit must NOT be resurrected"
    assert not engine.report.delta_merges
    assert engine.report.conflicts_overridden, "must report the plain override exactly as before this feature existed"
    print("OK: with no master_search_folders, behavior is byte-for-byte the original last-wins")


def test_same_field_changed_differently_is_a_flagged_conflict():
    master_dir = make_baseline_master_folder()
    try:
        masters = ["Fallout4.esm"]
        weap_a = rec(b"WEAP", FORM_ID, [Subrecord(b"DATA", struct.pack("<I", 20)), Subrecord(b"FULL", BASELINE_FULL)])
        weap_b = rec(b"WEAP", FORM_ID, [Subrecord(b"DATA", struct.pack("<I", 30)), Subrecord(b"FULL", BASELINE_FULL)])
        plugin_a = Plugin(header=make_header(masters), masters=masters,
                           top_groups=[Group(b"WEAP", 0, 0, 0, 0, [weap_a])], filename="ModA.esp")
        plugin_b = Plugin(header=make_header(masters), masters=masters,
                           top_groups=[Group(b"WEAP", 0, 0, 0, 0, [weap_b])], filename="ModB.esp")
        plugin_a = load_plugin(save_plugin(plugin_a), filename="ModA.esp")
        plugin_b = load_plugin(save_plugin(plugin_b), filename="ModB.esp")
        sources = [("ModA.esp", plugin_a), ("ModB.esp", plugin_b)]

        engine = MergeEngine("Merged.esp", master_search_folders=[master_dir])
        merged = engine.merge(sources)
        weap = _weap_record(merged)
        assert weap.find(b"DATA") == struct.pack("<I", 30), "last-loaded source's value wins for a genuinely conflicting field"
        assert engine.report.delta_merge_field_conflicts, "expected the same-field-different-edits conflict to be flagged"
        print("OK: two sources changing the SAME field differently is flagged, last-loaded wins that field:",
              engine.report.delta_merge_field_conflicts)
    finally:
        shutil.rmtree(master_dir)


def test_missing_baseline_falls_back_and_is_reported():
    empty_dir = tempfile.mkdtemp()
    try:
        sources = _sources_changing_different_fields()
        engine = MergeEngine("Merged.esp", master_search_folders=[empty_dir])
        merged = engine.merge(sources)
        weap = _weap_record(merged)
        assert weap.find(b"DATA") == BASELINE_DATA, "must fall back to last-wins when no baseline is found"
        assert not engine.report.delta_merges
        assert engine.report.delta_merge_no_baseline, "must explicitly report that no baseline was found"
        print("OK: a configured-but-empty master search folder falls back cleanly and says why:",
              engine.report.delta_merge_no_baseline)
    finally:
        shutil.rmtree(empty_dir)


def _ctda(marker: int) -> bytes:
    return bytes([marker]) + b"\x00" * 31


def test_repeating_subrecord_is_not_diffed():
    master_dir = make_baseline_master_folder()
    try:
        weap_baseline_extra = rec(b"WEAP", 0x00005678, [
            Subrecord(b"CTDA", _ctda(0)),
            Subrecord(b"DATA", BASELINE_DATA),
        ])
        plugin = Plugin(header=make_header([]), masters=[],
                         top_groups=[Group(b"WEAP", 0, 0, 0, 0, [weap_baseline_extra])], filename="Fallout4.esm")
        with open(os.path.join(master_dir, "Fallout4.esm"), "wb") as f:
            f.write(save_plugin(plugin))

        masters = ["Fallout4.esm"]
        weap_a = rec(b"WEAP", 0x00005678, [
            Subrecord(b"CTDA", _ctda(0)), Subrecord(b"CTDA", _ctda(1)),
            Subrecord(b"DATA", struct.pack("<I", 55)),
        ])
        weap_b = rec(b"WEAP", 0x00005678, [
            Subrecord(b"CTDA", _ctda(0)), Subrecord(b"CTDA", _ctda(2)),
            Subrecord(b"DATA", BASELINE_DATA),
        ])
        plugin_a = Plugin(header=make_header(masters), masters=masters,
                           top_groups=[Group(b"WEAP", 0, 0, 0, 0, [weap_a])], filename="ModA.esp")
        plugin_b = Plugin(header=make_header(masters), masters=masters,
                           top_groups=[Group(b"WEAP", 0, 0, 0, 0, [weap_b])], filename="ModB.esp")
        plugin_a = load_plugin(save_plugin(plugin_a), filename="ModA.esp")
        plugin_b = load_plugin(save_plugin(plugin_b), filename="ModB.esp")
        sources = [("ModA.esp", plugin_a), ("ModB.esp", plugin_b)]

        engine = MergeEngine("Merged.esp", master_search_folders=[master_dir])
        merged = engine.merge(sources)
        weap = next(r for r in merged.iter_records() if r.form_id & 0xFFFFFF == 0x005678)
        ctdas = weap.find_all(b"CTDA")
        assert len(ctdas) == 2, f"repeating CTDA must come from one source's whole set, not a merged union: {ctdas}"
        assert _ctda(2) in ctdas and _ctda(1) not in ctdas, \
            f"ModB's (last-loaded) CTDA set must win wholesale for the repeating code: {ctdas}"
        assert weap.find(b"DATA") == struct.pack("<I", 55), "ModA's earlier DATA edit must survive alongside ModB's CTDA"
        assert engine.report.delta_merges, "combining ModA's DATA edit with ModB's untouched-elsewhere record is a real delta merge"
        print("OK: a repeating subrecord code is never diffed, while a single-occurrence code elsewhere still is:",
              engine.report.delta_merges)
    finally:
        shutil.rmtree(master_dir)


def test_baseline_vmad_trailer_does_not_pollute_report():
    master_dir = make_baseline_master_folder()
    try:
        vmad_with_trailer = struct.pack("<hhh", 5, 2, 0) + b"FAKEFRAGMENTDATA"
        weap_baseline = rec(b"WEAP", 0x00009ABC, [
            Subrecord(b"VMAD", vmad_with_trailer),
            Subrecord(b"DATA", BASELINE_DATA),
        ])
        plugin = Plugin(header=make_header([]), masters=[],
                         top_groups=[Group(b"WEAP", 0, 0, 0, 0, [weap_baseline])], filename="Fallout4.esm")
        with open(os.path.join(master_dir, "Fallout4.esm"), "wb") as f:
            f.write(save_plugin(plugin))

        masters = ["Fallout4.esm"]
        weap_a = rec(b"WEAP", 0x00009ABC, [Subrecord(b"DATA", struct.pack("<I", 42))])
        weap_b = rec(b"WEAP", 0x00009ABC, [Subrecord(b"DATA", BASELINE_DATA)])
        plugin_a = Plugin(header=make_header(masters), masters=masters,
                           top_groups=[Group(b"WEAP", 0, 0, 0, 0, [weap_a])], filename="ModA.esp")
        plugin_b = Plugin(header=make_header(masters), masters=masters,
                           top_groups=[Group(b"WEAP", 0, 0, 0, 0, [weap_b])], filename="ModB.esp")
        plugin_a = load_plugin(save_plugin(plugin_a), filename="ModA.esp")
        plugin_b = load_plugin(save_plugin(plugin_b), filename="ModB.esp")
        sources = [("ModA.esp", plugin_a), ("ModB.esp", plugin_b)]

        engine = MergeEngine("Merged.esp", master_search_folders=[master_dir])
        merged = engine.merge(sources)
        weap = next(r for r in merged.iter_records() if r.form_id & 0xFFFFFF == 0x009ABC)

        assert weap.find(b"DATA") == struct.pack("<I", 42), "ModA's DATA edit must still be delta-merged"
        assert engine.report.delta_merges, "expected a real delta merge (DATA) despite the baseline's unrelated VMAD"
        assert not engine.report.vmad_fragments_unverified, \
            f"the baseline's own VMAD trailer must NOT be reported as an output risk: {engine.report.vmad_fragments_unverified}"
        weap_candidates = [c for c in engine._scan_candidates if c[1] == "WEAP:0x9abc"]
        assert len(weap_candidates) == 2, \
            f"expected exactly ModA's and ModB's own DATA subrecords as scan candidates, not the baseline's: {weap_candidates}"
        print("OK: a baseline record's own VMAD/scan findings never leak into the merged output's report")
    finally:
        shutil.rmtree(master_dir)


def main():
    test_delta_merge_keeps_both_edits_when_baseline_available()
    test_no_master_folder_is_unchanged_last_wins_behavior()
    test_same_field_changed_differently_is_a_flagged_conflict()
    test_missing_baseline_falls_back_and_is_reported()
    test_repeating_subrecord_is_not_diffed()
    test_baseline_vmad_trailer_does_not_pollute_report()
    print("\nALL DELTA-MERGE TESTS PASSED")


if __name__ == "__main__":
    main()
