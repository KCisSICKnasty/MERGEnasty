import sys

sys.path.insert(0, ".")

import struct

from mergenasty.esp.binary import Record, Subrecord, load_plugin, save_plugin, Plugin, Group


def make_header():
    subs = [Subrecord(b"HEDR", struct.pack("<fII", 1.0, 1, 0x800)), Subrecord(b"CNAM", b"tester\x00")]
    return Record(b"TES4", 0x1, 0, 0, 0, 0, subs)


def build_with_size_field(size_field):
    big = bytes(range(256)) * 400
    rec = Record(b"WRLD", 0, 0x800, 0, 44, 0, [Subrecord(b"EDID", b"W\x00"), Subrecord(b"OFST", big), Subrecord(b"CLSZ", b"abcd")])
    plugin = Plugin(header=make_header(), masters=[], top_groups=[Group(b"WRLD", 0, 0, 0, 0, [rec])], filename="t.esm")
    raw = bytearray(save_plugin(plugin))
    marker = b"XXXX\x04\x00" + struct.pack("<I", len(big)) + b"OFST"
    at = raw.index(marker) + len(marker)
    raw[at:at + 2] = struct.pack("<H", size_field)
    return bytes(raw), big


def test_reads_both_size_conventions_and_writes_vanilla_style():
    for size_field in (0, 0xFFFF):
        raw, big = build_with_size_field(size_field)
        plugin = load_plugin(raw, filename="t.esm")
        rec = next(r for r in plugin.iter_records() if r.type == b"WRLD")
        assert rec.find(b"OFST") == big, f"size field {size_field:#x}: large subrecord must round-trip exactly"
        assert rec.find(b"CLSZ") == b"abcd", f"size field {size_field:#x}: the subrecord after it must still parse"
    raw, _ = build_with_size_field(0)
    marker = b"XXXX\x04\x00" + struct.pack("<I", 256 * 400) + b"OFST"
    default_raw = save_plugin(load_plugin(raw, filename="t.esm"))
    at = default_raw.index(marker) + len(marker)
    assert struct.unpack_from("<H", default_raw, at)[0] == 0, "writer must use the vanilla size-field value 0"
    print("OK: XXXX large subrecords read with size field 0 or 0xFFFF; written like vanilla")


if __name__ == "__main__":
    test_reads_both_size_conventions_and_writes_vanilla_style()
