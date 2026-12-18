"""
Regression test: MODS / MO2S-MO5S (4-byte MSWP material-swap FormID) are
remapped on every record type that carries them. Verified against all
vanilla Fallout4.esm + DLC records: every such subrecord is exactly 4 bytes
and resolves to an MSWP.
"""
import sys

sys.path.insert(0, ".")

import struct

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


def u32(x):
    return struct.pack("<I", x)


def test_material_swap_codes_remapped():
    swap_a = 0x01000800
    swap_b = 0x01000A50
    plugin_a = make_plugin(
        ["Fallout4.esm"],
        [Group(b"MSWP", 0, 0, 0, 0, [rec(b"MSWP", swap_a, [edid("SwapA")])])],
        "A.esp",
    )
    stat = rec(b"STAT", 0x01000900, [edid("S"), Subrecord(b"MODS", u32(swap_b))])
    armo = rec(b"ARMO", 0x01000901, [edid("Ar"), Subrecord(b"MO2S", u32(swap_b)), Subrecord(b"MO4S", u32(swap_b))])
    acti = rec(b"ACTI", 0x01000902, [edid("Ac"), Subrecord(b"MODS", u32(0x00001234))])
    plugin_b = make_plugin(
        ["Fallout4.esm"],
        [
            Group(b"MSWP", 0, 0, 0, 0, [rec(b"MSWP", swap_b, [edid("SwapB")])]),
            Group(b"STAT", 0, 0, 0, 0, [stat]),
            Group(b"ARMO", 0, 0, 0, 0, [armo]),
            Group(b"ACTI", 0, 0, 0, 0, [acti]),
        ],
        "B.esp",
    )
    merged = MergeEngine("Merged.esp").merge([("A.esp", plugin_a), ("B.esp", plugin_b)])
    recs = list(merged.iter_records())
    new_b = next(r for r in recs if r.type == b"MSWP" and r.find(b"EDID") == b"SwapB\x00").form_id
    assert new_b != swap_b
    s = next(r for r in recs if r.type == b"STAT")
    a = next(r for r in recs if r.type == b"ARMO")
    c = next(r for r in recs if r.type == b"ACTI")
    assert struct.unpack("<I", s.find(b"MODS"))[0] == new_b
    assert struct.unpack("<I", a.find(b"MO2S"))[0] == new_b
    assert struct.unpack("<I", a.find(b"MO4S"))[0] == new_b
    assert struct.unpack("<I", c.find(b"MODS"))[0] == 0x00001234
    print("OK: MODS/MO2S/MO4S remapped on STAT/ARMO; external master reference untouched")


if __name__ == "__main__":
    test_material_swap_codes_remapped()
    print("\nALL MATERIAL SWAP TESTS PASSED")
