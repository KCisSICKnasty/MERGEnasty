import sys

sys.path.insert(0, ".")

import struct

from mergenasty.esp.binary import Group, Plugin, Record, Subrecord, load_plugin, save_plugin
from mergenasty.esp.merge import MergeEngine
from mergenasty.esp import fieldmap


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


def test_schema_knows_common_fields():
    assert 0 in fieldmap.schema_offsets_split(b"ARMO", b"RNAM", 4)[0]
    assert 0 in fieldmap.schema_offsets_split(b"REFR", b"NAME", 4)[0]


def test_external_master_index_is_remapped_in_unparsed_field():
    a = plugin("A.esp", ["Fallout4.esm", "DLCRobot.esm", "DLCCoast.esm"],
               [Group(b"ARMO", 0, 0, 0, 0, [rec(b"ARMO", 0x0000AAAA, [Subrecord(b"EDID", b"X\x00"), Subrecord(b"RNAM", struct.pack("<I", 0x01001234))])])])
    b = plugin("B.esp", ["Fallout4.esm", "DLCCoast.esm"],
               [Group(b"ARMO", 0, 0, 0, 0, [
                   rec(b"ARMO", 0x0000BBBB, [Subrecord(b"EDID", b"Y\x00"), Subrecord(b"RNAM", struct.pack("<I", 0x01005678))]),
                   rec(b"ARMO", 0x02000800, [Subrecord(b"EDID", b"Z\x00"), Subrecord(b"RNAM", struct.pack("<I", 0x02000800))]),
               ])])
    eng = MergeEngine("out.esp")
    merged = eng.merge([("A.esp", a), ("B.esp", b)])
    masters = [m.lower() for m in merged.masters]
    coast = masters.index("dlccoast.esm")
    robot = masters.index("dlcrobot.esm")
    got = {}
    for r in merged.iter_records():
        got[r.find(b"EDID")] = struct.unpack("<I", r.find(b"RNAM"))[0]
    assert got[b"X\x00"] == (robot << 24) | 0x1234
    assert got[b"Y\x00"] == (coast << 24) | 0x5678
    own = got[b"Z\x00"]
    assert own >> 24 == len(merged.masters)
    for r in merged.iter_records():
        if r.find(b"EDID") == b"Z\x00":
            assert r.form_id == own


def test_unknown_own_id_left_alone():
    b = plugin("B.esp", ["Fallout4.esm"],
               [Group(b"ARMO", 0, 0, 0, 0, [rec(b"ARMO", 0x0000BBBB, [Subrecord(b"EDID", b"Y\x00"), Subrecord(b"RNAM", struct.pack("<I", 0x01009999))])])])
    eng = MergeEngine("out.esp")
    merged = eng.merge([("B.esp", b)])
    r = next(merged.iter_records())
    assert struct.unpack("<I", r.find(b"RNAM"))[0] == 0x01009999


if __name__ == "__main__":
    test_schema_knows_common_fields()
    test_external_master_index_is_remapped_in_unparsed_field()
    test_unknown_own_id_left_alone()
    print("ALL SCHEMA MASTER-REMAP TESTS PASSED")
