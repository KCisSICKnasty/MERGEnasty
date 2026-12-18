import sys

sys.path.insert(0, ".")

import struct

from mergenasty.esp.binary import Group, Plugin, Record, Subrecord, load_plugin, save_plugin
from mergenasty.esp.merge import MergeEngine
from mergenasty.esp import xeditschema


def make_header(masters):
    subs = [Subrecord(b"HEDR", struct.pack("<fII", 1.0, 10, 0x800))]
    for m in masters:
        subs.append(Subrecord(b"MAST", m.encode() + b"\x00"))
        subs.append(Subrecord(b"DATA", struct.pack("<Q", 0)))
    return Record(b"TES4", 0, 0, 0, 0, 0, subs)


def rec(rtype, form_id, subs):
    return Record(rtype, 0, form_id, 0, 131, 0, subs)


def plugin(name, masters, groups):
    p = Plugin(header=make_header(masters), masters=masters, top_groups=groups, filename=name)
    return load_plugin(save_plugin(p), filename=name)


def test_layout_facts():
    assert xeditschema.formid_offsets(b"NPC_", b"RNAM", b"\x01\x02\x03\x04") == ([0], [])
    assert xeditschema.formid_offsets(b"NPC_", b"TPTA", bytes(52)) == ([i * 4 for i in range(13)], [])
    assert xeditschema.formid_offsets(b"NPC_", b"PRKR", bytes(5)) == ([0], [])
    assert xeditschema.formid_offsets(b"NPC_", b"ACBS", bytes(20)) == ([], [])
    assert xeditschema.formid_offsets(b"NPC_", b"MWGT", bytes(12)) == ([], [])
    assert xeditschema.formid_offsets(b"ARMO", b"RNAM", bytes(4)) == ([0], [])
    assert xeditschema.formid_offsets(b"NPC_", b"ZZZZ", bytes(4)) is None
    assert xeditschema.formid_offsets(b"NPC_", b"RNAM", bytes(7)) is None


def test_union_member_is_candidate():
    cert, cand = xeditschema.formid_offsets(b"NPC_", b"COED", bytes(12))
    assert cert == [0]
    assert cand == [4]


def test_npc_fields_follow_merged_master_order():
    a = plugin("A.esp", ["Fallout4.esm", "DLCRobot.esm", "DLCCoast.esm"],
               [Group(b"NPC_", 0, 0, 0, 0, [rec(b"NPC_", 0x0000AAAA, [
                   Subrecord(b"EDID", b"A\x00"), Subrecord(b"RNAM", struct.pack("<I", 0x01001111))])])])
    b = plugin("B.esp", ["Fallout4.esm", "DLCCoast.esm"],
               [Group(b"NPC_", 0, 0, 0, 0, [
                   rec(b"NPC_", 0x0000BBBB, [
                       Subrecord(b"EDID", b"B\x00"),
                       Subrecord(b"TPLT", struct.pack("<I", 0x01002222)),
                       Subrecord(b"PKID", struct.pack("<I", 0x02000801)),
                       Subrecord(b"ZNAM", struct.pack("<I", 0x01003333)),
                       Subrecord(b"MWGT", struct.pack("<III", 0x01004444, 0, 0))]),
                   rec(b"NPC_", 0x02000801, [Subrecord(b"EDID", b"C\x00")]),
               ])])
    eng = MergeEngine("out.esp")
    merged = eng.merge([("A.esp", a), ("B.esp", b)])
    masters = [m.lower() for m in merged.masters]
    coast = masters.index("dlccoast.esm")
    robot = masters.index("dlcrobot.esm")
    by = {r.find(b"EDID"): r for r in merged.iter_records()}
    assert struct.unpack("<I", by[b"A\x00"].find(b"RNAM"))[0] == (robot << 24) | 0x1111
    rb = by[b"B\x00"]
    assert struct.unpack("<I", rb.find(b"TPLT"))[0] == (coast << 24) | 0x2222
    assert struct.unpack("<I", rb.find(b"ZNAM"))[0] == (coast << 24) | 0x3333
    assert struct.unpack("<I", rb.find(b"PKID"))[0] == by[b"C\x00"].form_id
    assert struct.unpack("<III", rb.find(b"MWGT"))[0] == 0x01004444
    assert eng.report.xedit_fields_remapped >= 3


if __name__ == "__main__":
    test_layout_facts()
    test_union_member_is_candidate()
    test_npc_fields_follow_merged_master_order()
    print("ALL XEDIT SCHEMA TESTS PASSED")
