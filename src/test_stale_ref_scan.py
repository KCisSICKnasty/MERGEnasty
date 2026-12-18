"""
Regression test for MergeEngine._scan_for_stale_refs.

Originally this only flagged a self-reference embedded in a subrecord
fieldmap.py doesn't understand, for manual review in xEdit. After a real
comparison run against a working merge tool (PALADIN) found this produced
over a thousand genuinely broken self-references in one plugin alone --
because leaving them unfixed is far more damaging than the original design
anticipated -- _scan_for_stale_refs was promoted from "detect and flag" to
"detect and fix": an EXACT match against one of a source's own (finite,
fully-known) old FormIDs is corrected in place, not just reported. These
tests now verify both: the fix actually lands in the merged output's raw
bytes, and the report still discloses that it happened.
"""
import sys

sys.path.insert(0, ".")

import struct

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


def test_stale_ref_is_flagged():
    masters = ["Fallout4.esm"]
    target = rec(b"QUST", 0x01000900, [Subrecord(b"EDID", b"TargetQuest\x00")])
    referrer = rec(b"MISC", 0x01000901, [
        Subrecord(b"EDID", b"ReferrerMisc\x00"),
        Subrecord(b"ZZZZ", struct.pack("<I", 0x01000900)),
    ])
    top = [Group(b"QUST", 0, 0, 0, 0, [target]), Group(b"MISC", 0, 0, 0, 0, [referrer])]
    plugin = Plugin(header=make_header(masters), masters=masters, top_groups=top, filename="Source.esp")
    plugin = load_plugin(save_plugin(plugin), filename="Source.esp")

    engine = MergeEngine("Merged.esp")
    merged = engine.merge([("Source.esp", plugin)])

    fixed = engine.report.validated_external_remaps
    assert fixed.get("MISC ZZZZ") == 1, f"the embedded own FormID should be fixed while the record is converted: {fixed}"
    assert not engine.report.possible_stale_refs, "fixed up front, so the late scan has nothing left to patch"

    referrer_out = next(r for r in merged.iter_records() if r.type == b"MISC")
    new_target = next(r for r in merged.iter_records() if r.type == b"QUST")
    data_bytes = referrer_out.find(b"ZZZZ")
    (patched_value,) = struct.unpack("<I", data_bytes)
    assert patched_value == new_target.form_id, (
        f"the DATA subrecord's raw bytes must actually contain the renumbered target's NEW FormID "
        f"({new_target.form_id:08X}), not just be flagged while staying stale: got {patched_value:08X}"
    )
    assert patched_value != 0x01000900, "the OLD FormID must not still be sitting in the output bytes"
    print("OK: a self-reference embedded in an unrecognized subrecord is corrected in place, and disclosed:")
    for line in engine.report.possible_stale_refs:
        print("   ", line)


def test_unrelated_bytes_not_flagged():
    masters = ["Fallout4.esm"]
    target = rec(b"QUST", 0x01000900, [Subrecord(b"EDID", b"TargetQuest\x00")])
    referrer = rec(b"MISC", 0x01000901, [
        Subrecord(b"EDID", b"UnrelatedMisc\x00"),
        Subrecord(b"DATA", struct.pack("<I", 0x12345678)),
    ])
    top = [Group(b"QUST", 0, 0, 0, 0, [target]), Group(b"MISC", 0, 0, 0, 0, [referrer])]
    plugin = Plugin(header=make_header(masters), masters=masters, top_groups=top, filename="Source2.esp")
    plugin = load_plugin(save_plugin(plugin), filename="Source2.esp")

    engine = MergeEngine("Merged2.esp")
    engine.merge([("Source2.esp", plugin)])

    assert not engine.report.possible_stale_refs, \
        f"must not flag unrelated numeric data as a stale reference: {engine.report.possible_stale_refs}"
    print("OK: unrelated raw bytes are never flagged")


def test_external_master_formids_not_scanned():
    masters = ["Fallout4.esm"]
    target = rec(b"QUST", 0x01000900, [Subrecord(b"EDID", b"TargetQuest\x00")])
    referrer = rec(b"MISC", 0x01000901, [
        Subrecord(b"EDID", b"ExternalRefMisc\x00"),
        Subrecord(b"DATA", struct.pack("<I", 0x00000010)),
    ])
    top = [Group(b"QUST", 0, 0, 0, 0, [target]), Group(b"MISC", 0, 0, 0, 0, [referrer])]
    plugin = Plugin(header=make_header(masters), masters=masters, top_groups=top, filename="Source3.esp")
    plugin = load_plugin(save_plugin(plugin), filename="Source3.esp")

    engine = MergeEngine("Merged3.esp")
    engine.merge([("Source3.esp", plugin)])

    assert not engine.report.possible_stale_refs, \
        f"external-master-style ids must never trigger the own-record scan: {engine.report.possible_stale_refs}"
    print("OK: external-master-style ids are never in scope for the scan")


def test_scan_leaves_height_data_alone():
    masters = ["Fallout4.esm"]
    navm = rec(b"NAVM", 0x01000001, [])
    cell = rec(b"CELL", 0x00001000, [Subrecord(b"EDID", b"C\x00"), Subrecord(b"MHDT", struct.pack("<II", 7, 0x01000001))])
    top = [Group(b"NAVM", 0, 0, 0, 0, [navm]), Group(b"MISC", 0, 0, 0, 0, [cell])]
    plugin = Plugin(header=make_header(masters), masters=masters, top_groups=top, filename="Source.esp")
    plugin = load_plugin(save_plugin(plugin), filename="Source.esp")
    engine = MergeEngine("Merged.esp")
    merged = engine.merge([("Source.esp", plugin)])
    for r in merged.iter_records():
        if r.type == b"CELL":
            assert r.find(b"MHDT") == struct.pack("<II", 7, 0x01000001)


def main():
    test_scan_leaves_height_data_alone()
    test_stale_ref_is_flagged()
    test_unrelated_bytes_not_flagged()
    test_external_master_formids_not_scanned()
    print("\nALL STALE-REFERENCE SCAN TESTS PASSED")


if __name__ == "__main__":
    main()
