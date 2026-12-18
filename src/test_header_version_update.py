import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mergenasty.esp.header_version import read_header_version, update_header_bytes, update_headers


def make_plugin(version, extra=b""):
    hedr = b"HEDR" + struct.pack("<H", 12) + struct.pack("<fII", version, 3, 0x801)
    cnam = b"CNAM" + struct.pack("<H", 4) + b"kc\x00\x00"
    body = hedr + cnam
    header = b"TES4" + struct.pack("<IIIHHI", len(body), 0, 0, 0, 131, 0) + body
    return header + extra


def check(cond, msg):
    if not cond:
        print("FAIL:", msg)
        sys.exit(1)


def main():
    group = b"GRUP" + struct.pack("<I", 24) + b"WEAP" + b"\x00" * 12
    old = make_plugin(0.95, group)
    new, version, changed = update_header_bytes(old)
    check(changed and abs(version - 0.95) < 1e-6, "0.95 header detected")
    check(read_header_version(new) == 1.0, "header now 1.0")
    diff = [i for i in range(len(old)) if old[i] != new[i]]
    check(len(diff) <= 4 and all(30 <= i < 34 for i in diff), "only the version float bytes changed")
    check(len(new) == len(old), "length unchanged")

    same, version, changed = update_header_bytes(make_plugin(1.0))
    check(not changed and same == make_plugin(1.0), "1.0 header untouched")
    same, version, changed = update_header_bytes(make_plugin(0.94))
    check(not changed, "0.94 header untouched like the xEdit script")
    same, version, changed = update_header_bytes(b"not a plugin at all")
    check(not changed and version is None, "non-plugin ignored")

    with tempfile.TemporaryDirectory() as d:
        sub = os.path.join(d, "mods", "a")
        os.makedirs(sub)
        p1 = os.path.join(sub, "one.esp")
        p2 = os.path.join(d, "two.ESL")
        p3 = os.path.join(d, "three.esm")
        p4 = os.path.join(d, "notes.txt")
        for path, data in ((p1, make_plugin(0.95)), (p2, make_plugin(0.95)), (p3, make_plugin(1.0)), (p4, b"x")):
            with open(path, "wb") as f:
                f.write(data)
        lines = []
        dry = update_headers([d], log=lines.append, dry_run=True)
        check(dry == 2, "dry run counts two plugins")
        with open(p1, "rb") as f:
            check(read_header_version(f.read()) != 1.0, "dry run writes nothing")
        count = update_headers([d], log=lines.append)
        check(count == 2, "two plugins updated")
        for path in (p1, p2, p3):
            with open(path, "rb") as f:
                check(read_header_version(f.read()) == 1.0, path + " is 1.0")
        check(update_headers([d], log=lines.append) == 0, "second run updates nothing")
    print("ALL HEADER VERSION UPDATE TESTS PASSED")


if __name__ == "__main__":
    main()
