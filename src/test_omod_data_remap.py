"""
Regression test for OMOD (object modification) FormID remapping -- the
"OMOD DATA properties" half of bug 1b in the PALADIN comparison report.
OMOD DATA holds an attach point, attach-parent slots, includes and a
property list whose FormID-typed values (value type 4 and 6) point at
keywords, enchantments, weapons, material swaps and so on; plus LNAM,
MODS, MNAM and FNAM carry more FormIDs. None of them were remapped, so
after a merge they kept pointing at the source's old numbering.

Two sources list the same external masters in OPPOSITE orders, so the
master-index translation is exercised as well as plain own-record
renumbering. A property of a non-FormID value type holding a number that
happens to equal an own FormID must NOT be touched.
"""
import sys

sys.path.insert(0, ".")

import struct

from mergenasty.esp import fieldmap
from mergenasty.esp.binary import Group, Plugin, Record, Subrecord, load_plugin, save_plugin
from mergenasty.esp.merge import MergeEngine


def make_header(masters):
    subs = [Subrecord(b"HEDR", struct.pack("<fII", 1.0, 10, 0x800)), Subrecord(b"CNAM", b"tester\x00")]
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


def prop(value_type, function_type, prop_id, value1, value2=0):
    return struct.pack("<IIHHIII", value_type, function_type, prop_id, 0, value1, value2, 0)


def omod_data(attach, slots, includes, props, items=0):
    out = struct.pack("<II", len(includes), len(props)) + b"\x00\x00" + b"WEAP" + b"\x00\x00"
    out += struct.pack("<II", attach, len(slots)) + b"".join(struct.pack("<I", x) for x in slots)
    out += struct.pack("<I", items) + b"\x00" * (8 * items)
    out += b"".join(struct.pack("<I", x) + b"\x00\x00\x00" for x in includes)
    out += b"".join(props)
    return out


def parse(data):
    include_count, property_count = struct.unpack_from("<II", data, 0)
    attach, slot_count = struct.unpack_from("<II", data, 16)
    slots = list(struct.unpack_from("<%dI" % slot_count, data, 24))
    off = 24 + 4 * slot_count + 4
    includes = [struct.unpack_from("<I", data, off + 7 * i)[0] for i in range(include_count)]
    off += 7 * include_count
    props = [struct.unpack_from("<IIHHIII", data, off + 24 * i) for i in range(property_count)]
    return attach, slots, includes, props


def test_omod_references_follow_the_merge():
    masters_a = ["Fallout4.esm", "DLCRobot.esm"]
    a_kw = rec(b"KYWD", (2 << 24) | 0x000800, [edid("AKeyword")])
    plugin_a = make_plugin(masters_a, [Group(b"KYWD", 0, 0, 0, 0, [a_kw])], "A.esp")

    masters_b = ["DLCRobot.esm", "Fallout4.esm"]
    own = 2 << 24
    b_kw = rec(b"KYWD", own | 0x000800, [edid("BKeyword")])
    b_misc = rec(b"MISC", own | 0x000801, [edid("BLooseMod")])
    b_base = rec(b"OMOD", own | 0x000802, [edid("BBaseMod")])
    fallout_kw = (1 << 24) | 0x000123
    robot_ench = (0 << 24) | 0x000456
    props = [
        prop(4, 2, 1, robot_ench, 562),
        prop(6, 1, 77, own | 0x000800, 0x42dc0000),
        prop(0, 2, 9, own | 0x000800, 5),
        prop(1, 1, 4, 0x3e19999a, 0),
    ]
    b_mod = rec(b"OMOD", own | 0x000803, [
        edid("BMod"),
        Subrecord(b"DATA", omod_data(fallout_kw, [own | 0x000800], [own | 0x000802], props)),
        Subrecord(b"LNAM", struct.pack("<I", own | 0x000801)),
        Subrecord(b"MNAM", struct.pack("<II", own | 0x000800, fallout_kw)),
        Subrecord(b"FNAM", struct.pack("<I", fallout_kw)),
        Subrecord(b"MODS", struct.pack("<I", (1 << 24) | 0x000999)),
    ])
    plugin_b = make_plugin(masters_b, [
        Group(b"KYWD", 0, 0, 0, 0, [b_kw]), Group(b"MISC", 0, 0, 0, 0, [b_misc]),
        Group(b"OMOD", 0, 0, 0, 0, [b_base, b_mod])], "B.esp")

    engine = MergeEngine("Merged.esp")
    merged = engine.merge([("A.esp", plugin_a), ("B.esp", plugin_b)])
    names = [m.lower() for m in merged.masters]
    assert names == ["fallout4.esm", "dlcrobot.esm"], names
    fo4, robot, self_idx = names.index("fallout4.esm"), names.index("dlcrobot.esm"), len(names)

    by_edid = {r.find(b"EDID"): r for r in merged.iter_records()}
    new_kw = by_edid[b"BKeyword\x00"].form_id
    new_misc = by_edid[b"BLooseMod\x00"].form_id
    new_base = by_edid[b"BBaseMod\x00"].form_id
    assert new_kw >> 24 == self_idx and (new_kw & 0xFFFFFF) != 0x000800, f"B's keyword must be renumbered: {new_kw:08X}"

    mod = by_edid[b"BMod\x00"]
    attach, slots, includes, out_props = parse(mod.find(b"DATA"))
    assert attach == (fo4 << 24) | 0x000123, f"attach point must follow the master reorder: {attach:08X}"
    assert slots == [new_kw], f"slot keyword must be the renumbered own keyword: {[hex(x) for x in slots]}"
    assert includes == [new_base], f"include must point at the renumbered base mod: {[hex(x) for x in includes]}"
    assert out_props[0][4] == (robot << 24) | 0x000456 and out_props[0][5] == 562, "FormID,Int property: value 1 remapped, value 2 kept"
    assert out_props[1][4] == new_kw and out_props[1][5] == 0x42dc0000, "FormID,Float property: value 1 remapped, float kept"
    assert out_props[2][4] == (own | 0x000800), "an Int property holding a number equal to an own FormID must NOT be touched"
    assert out_props[3][4] == 0x3e19999a, "a Float property must not be touched"
    assert struct.unpack("<I", mod.find(b"LNAM"))[0] == new_misc
    assert list(struct.unpack("<II", mod.find(b"MNAM"))) == [new_kw, (fo4 << 24) | 0x000123]
    assert struct.unpack("<I", mod.find(b"FNAM"))[0] == (fo4 << 24) | 0x000123
    assert struct.unpack("<I", mod.find(b"MODS"))[0] == (fo4 << 24) | 0x000999
    print("OK: OMOD DATA / LNAM / MNAM / FNAM / MODS references follow own renumbering and master reordering")


def test_unverified_shapes_are_left_alone():
    remap = lambda x: x ^ 0x0F000000
    with_items = omod_data(0x01000123, [], [], [], items=1)
    new, understood = fieldmap.fix_record(b"OMOD", b"DATA", with_items, remap)
    assert new == with_items and understood is None, "non-zero item count: layout unverified, leave alone and say so"
    odd_type = omod_data(0x01000123, [], [], [prop(3, 0, 1, 0x01000124)])
    new, understood = fieldmap.fix_record(b"OMOD", b"DATA", odd_type, remap)
    assert new == odd_type and understood is None, "unverified value type: leave alone and say so"
    truncated = omod_data(0x01000123, [], [], [prop(4, 0, 1, 0x01000124)])[:-3]
    new, understood = fieldmap.fix_record(b"OMOD", b"DATA", truncated, remap)
    assert new == truncated and understood is None, "length mismatch: leave alone and say so"
    print("OK: unverified OMOD DATA shapes are untouched and routed to the reference scan as unparsed")


def main():
    test_omod_references_follow_the_merge()
    test_unverified_shapes_are_left_alone()
    print("\nALL OMOD REMAP TESTS PASSED")


if __name__ == "__main__":
    main()
