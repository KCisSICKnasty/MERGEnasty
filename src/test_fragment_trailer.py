import struct
from mergenasty.esp import fieldmap as F


def _entry(name, props):
    b = struct.pack("<H", len(name)) + name + b"\x00" + struct.pack("<H", len(props))
    for pname, fid in props:
        b += struct.pack("<H", len(pname)) + pname + b"\x01\x01" + struct.pack("<HhI", 0, -1, fid)
    return b


def _vmad(head):
    frag = struct.pack("<HHB", 2, 0, 1) + struct.pack("<H", 3) + b"a:b" + struct.pack("<H", 4) + b"Frag"
    return struct.pack("<hhh", 6, 2, 0) + head + _entry(b"a:b", [(b"Prop", 0x0100088F)]) + struct.pack("<H", 1) + frag


def run():
    remap = lambda f: 0x09001B2B if f == 0x0100088F else f
    for rtype, head in ((b"TERM", b"\x03"), (b"PERK", b"\x02"), (b"INFO", b"\x02\x00"), (b"PACK", b"\x02\x00"), (b"SCEN", b"\x02\x00")):
        v = _vmad(head)
        nd, _ = F.fix_record(rtype, b"VMAD", v, remap)
        assert len(nd) == len(v), rtype
        assert struct.pack("<I", 0x09001B2B) in nd, rtype
        assert struct.pack("<I", 0x0100088F) not in nd, rtype
        assert nd.endswith(b"Frag"), rtype
    bad = struct.pack("<hhh", 6, 2, 0) + b"\x03\xff\xff"
    nd, _ = F.fix_record(b"TERM", b"VMAD", bad, remap)
    assert nd == bad
    print("ALL FRAGMENT TRAILER TESTS PASSED")


if __name__ == "__main__":
    run()
