import sys
import struct

sys.path.insert(0, ".")

from mergenasty.esp import fieldmap
from mergenasty.esp.binary import Group, Plugin, Record, Subrecord, load_plugin, save_plugin
from mergenasty.esp.merge import MergeEngine


def make_header(masters):
    subs = [Subrecord(b"HEDR", struct.pack("<fII", 1.0, 10, 0x800)), Subrecord(b"CNAM", b"tester\x00")]
    for m in masters:
        subs.append(Subrecord(b"MAST", m.encode() + b"\x00"))
        subs.append(Subrecord(b"DATA", struct.pack("<Q", 0)))
    return Record(b"TES4", 0x1, 0, 0, 0, 0, subs)


def make_plugin(masters, top_groups, filename):
    plugin = Plugin(header=make_header(masters), masters=masters, top_groups=top_groups, filename=filename)
    return load_plugin(save_plugin(plugin), filename=filename)


class FakeLookup:
    def __init__(self, plugin):
        self.plugin = plugin

    def get_baseline(self, origin, local_id):
        for r in self.plugin.iter_records():
            if r.form_id & 0xFFFFFF == local_id:
                return r

    def get_owning_plugin(self, origin):
        return self.plugin


def quest(flags_list, extra=b"\x00"):
    subs = [Subrecord(b"EDID", b"Q\x00"), Subrecord(b"DNAM", extra)]
    for f in flags_list:
        subs.append(Subrecord(b"ALST", b"\x00" * 4))
        subs.append(Subrecord(b"FNAM", struct.pack("<I", f)))
    return Record(b"QUST", 0, 0x00000900, 0, 44, 0, subs)


def test_repeating_subrecords_position_matched():
    base = make_plugin([], [Group(b"QUST", 0, 0, 0, 0, [quest([1, 1, 1])])], "Fallout4.esm")
    a = make_plugin(["Fallout4.esm"], [Group(b"QUST", 0, 0, 0, 0, [quest([1, 3, 1])])], "FixA.esp")
    b = make_plugin(["Fallout4.esm"], [Group(b"QUST", 0, 0, 0, 0, [quest([1, 1, 1], b"\x07")])], "FixB.esp")
    engine = MergeEngine("Merged.esp")
    engine.master_lookup = FakeLookup(base)
    merged = engine.merge([("FixA.esp", a), ("FixB.esp", b)])
    q = [r for r in merged.iter_records() if r.type == b"QUST"][0]
    fn = [struct.unpack("<I", s.data)[0] for s in q.subrecords if s.code == b"FNAM"]
    assert fn == [1, 3, 1], fn
    assert q.find(b"DNAM") == b"\x07"
    print("OK: repeating subrecords with an identical layout keep both sources' edits")


def test_cell_formid_fields_remapped():
    remap = lambda fid: fid + 0x01000000
    assert fieldmap.fix_record(b"CELL", b"XLCN", struct.pack("<I", 0x10), remap)[0] == struct.pack("<I", 0x01000010)
    xpri = struct.pack("<II", 1, 2)
    assert fieldmap.fix_record(b"CELL", b"XPRI", xpri, remap)[0] == struct.pack("<II", 0x01000001, 0x01000002)
    xcri = struct.pack("<II", 1, 2) + struct.pack("<I", 0xABCD) + struct.pack("<II", 5, 0)
    out, ok = fieldmap.fix_record(b"CELL", b"XCRI", xcri, remap)
    assert ok and out == struct.pack("<II", 1, 2) + struct.pack("<I", 0xABCD) + struct.pack("<II", 0x01000005, 0)
    bad = struct.pack("<II", 1, 3) + b"\x00" * 4
    assert fieldmap.fix_record(b"CELL", b"XCRI", bad, remap) == (bad, None)
    print("OK: CELL location/climate/region/precombine reference fields are remapped")


def test_obts_and_xlkr():
    remap = lambda fid: fid + 0x01000000
    obts = struct.pack("<II", 1, 1) + bytes([0, 0, 0, 0]) + b"\xff\xff" + b"\x01" + b"\x01" + struct.pack("<I", 0x800) \
        + b"\x00\x00" + struct.pack("<I", 0x900) + b"\x00\x00\x01" \
        + bytes([4, 0, 0, 0, 0, 0, 0, 0, 5, 0, 0, 0]) + struct.pack("<I", 0xA00) + struct.pack("<I", 1) + struct.pack("<f", 0)
    out, ok = fieldmap.fix_record(b"WEAP", b"OBTS", obts, remap)
    assert ok
    assert struct.unpack_from("<I", out, 16)[0] == 0x01000800
    assert struct.unpack_from("<I", out, 22)[0] == 0x01000900
    assert struct.unpack_from("<I", out, 29 + 12)[0] == 0x01000A00
    assert struct.unpack_from("<I", out, 29 + 16)[0] == 1
    out, ok = fieldmap.fix_record(b"REFR", b"XLKR", struct.pack("<II", 5, 6), remap)
    assert ok and out == struct.pack("<II", 0x01000005, 0x01000006)
    print("OK: OBTS keywords/includes/FormID properties and 8-byte XLKR are remapped")


def test_validated_external_remap():
    master_a = make_plugin([], [Group(b"KYWD", 0, 0, 0, 0, [Record(b"KYWD", 0, 0x00000805, 0, 44, 0, [Subrecord(b"EDID", b"K\x00")])])], "A.esm")
    master_b = make_plugin([], [Group(b"KYWD", 0, 0, 0, 0, [Record(b"KYWD", 0, 0x00000805, 0, 44, 0, [Subrecord(b"EDID", b"L\x00")])])], "B.esm")
    s1 = make_plugin(["A.esm"], [Group(b"MISC", 0, 0, 0, 0, [Record(b"MISC", 0, 0x01000800, 0, 44, 0, [
        Subrecord(b"EDID", b"M1\x00"), Subrecord(b"ZZZZ", struct.pack("<III", 0x00000805, 0x00000806, 0x12345678))])])], "S1.esp")
    s2 = make_plugin(["B.esm", "A.esm"], [Group(b"MISC", 0, 0, 0, 0, [Record(b"MISC", 0, 0x02000800, 0, 44, 0, [
        Subrecord(b"EDID", b"M2\x00"), Subrecord(b"ZZZZ", struct.pack("<III", 0x01000805, 0x01000806, 0x00000805))])])], "S2.esp")

    class Lookup:
        def get_owning_plugin(self, origin):
            return {"a.esm": master_a, "b.esm": master_b}.get(origin.lower())

        def get_baseline(self, origin, local_id):
            return None
    engine = MergeEngine("Merged.esp")
    engine.master_lookup = Lookup()
    merged = engine.merge([("S1.esp", s1), ("S2.esp", s2)])
    a_idx = merged.masters.index("A.esm")
    b_idx = merged.masters.index("B.esm")
    recs = {r.find(b"EDID"): r for r in merged.iter_records() if r.type == b"MISC"}
    z2 = struct.unpack("<III", recs[b"M2\x00"].find(b"ZZZZ"))
    assert z2[0] == (a_idx << 24) | 0x805, z2
    assert z2[1] == 0x01000806, "a value that isn't a real record in that master stays untouched"
    assert z2[2] == (b_idx << 24) | 0x805
    print("OK: unparsed subrecords get exact, master-verified FormIDs re-indexed")


def test_ctda_params_and_own_refs_in_unparsed():
    a_rec = Record(b"KYWD", 0, 0x01000805, 0, 44, 0, [Subrecord(b"EDID", b"AKw\x00")])
    a = make_plugin(["Fallout4.esm"], [Group(b"KYWD", 0, 0, 0, 0, [a_rec])], "A.esp")
    kw = Record(b"KYWD", 0, 0x02000900, 0, 44, 0, [Subrecord(b"EDID", b"BKw\x00")])
    ctda = struct.pack("<B3sfHHIIIII", 0, b"\x00" * 3, 1.0, 560, 0, 0x01000805, 0x00000123, 0, 0, 0)
    gctda = struct.pack("<B3sIHHIIIII", 0x04, b"\x00" * 3, 0x02000900, 560, 0, 0x00000123, 0, 0, 0, 0)
    misc = Record(b"MISC", 0, 0x02000901, 0, 44, 0, [Subrecord(b"EDID", b"BMisc\x00"), Subrecord(b"CTDA", ctda),
                                                    Subrecord(b"CTDA", gctda), Subrecord(b"ZZZZ", struct.pack("<I", 0x02000900))])
    b = make_plugin(["Fallout4.esm", "A.esp"], [Group(b"KYWD", 0, 0, 0, 0, [kw]), Group(b"MISC", 0, 0, 0, 0, [misc])], "B.esp")
    eng = MergeEngine("M.esp")
    out = eng.merge([("A.esp", a), ("B.esp", b)])
    by = {r.find(b"EDID"): r for r in out.iter_records()}
    akw, bkw = by[b"AKw\x00"].form_id, by[b"BKw\x00"].form_id
    m = by[b"BMisc\x00"]
    c1, c2 = [s.data for s in m.subrecords if s.code == b"CTDA"]
    assert struct.unpack_from("<I", c1, 12)[0] == akw, hex(struct.unpack_from("<I", c1, 12)[0])
    assert struct.unpack_from("<I", c1, 16)[0] == 0x00000123
    assert struct.unpack_from("<I", c2, 4)[0] == bkw
    assert struct.unpack("<I", m.find(b"ZZZZ"))[0] == bkw
    print("OK: CTDA params, global comparison values and own refs in unparsed data are remapped up front")


def test_vmad_object_format2_layout():
    real = bytes.fromhex("060002000100110064656661756c747265666f6e646561746800010007006d79517565737401010000ffff1b090001")
    seen = []
    new, understood = fieldmap.fix_record(b"NPC_", b"VMAD", real, lambda x: seen.append(x) or 0x05000ABC)
    assert seen == [0x0100091B], [hex(x) for x in seen]
    assert new[-8:-4] == bytes.fromhex("0000ffff") and new[-4:] == struct.pack("<I", 0x05000ABC)
    print("OK: VMAD object format 2 reads the FormID after the unused/alias words")


def test_xclc_land_hide_flags_not_masked():
    from mergenasty.esp.merge import _cmp_norm
    base = struct.pack("<iiB3s", 3, -2, 0x00, b"\x00\x00\x00")
    hidden = struct.pack("<iiB3s", 3, -2, 0x05, b"\x00\x00\x00")
    junk = struct.pack("<iiB3s", 3, -2, 0x00, b"\xAB\xCD\xEF")
    assert _cmp_norm(b"XCLC", base) != _cmp_norm(b"XCLC", hidden)
    assert _cmp_norm(b"XCLC", base) == _cmp_norm(b"XCLC", junk)
    print("OK: XCLC land-hide flags still count as a change; only the 3 unused bytes are ignored")


def main():
    test_xclc_land_hide_flags_not_masked()
    test_repeating_subrecords_position_matched()
    test_cell_formid_fields_remapped()
    test_obts_and_xlkr()
    test_validated_external_remap()
    test_ctda_params_and_own_refs_in_unparsed()
    test_vmad_object_format2_layout()
    print("\nALL POSITIONAL MERGE / CELL FIELD TESTS PASSED")


if __name__ == "__main__":
    main()
