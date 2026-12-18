import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mergenasty.ba2 import archive, writer


def _dds(w, h, mips, fourcc=b"DXT1", cube=False):
    hdr = bytearray(124)
    struct.pack_into("<IIIIIII", hdr, 0, 124, 0x1 | 0x2 | 0x4 | 0x1000 | 0x20000, h, w, 0, 0, mips)
    struct.pack_into("<II4s", hdr, 72, 32, 0x4, fourcc)
    struct.pack_into("<I", hdr, 104, 0x1000 | 0x400000 | 0x8)
    if cube:
        struct.pack_into("<I", hdr, 108, 0x200 | 0xFC00)
    bpp = 4 if fourcc == b"DXT1" else 8
    size = 0
    ww, hh = w, h
    for _ in range(mips):
        size += max(1, (ww + 3) // 4) * max(1, (hh + 3) // 4) * (bpp * 2)
        ww, hh = max(1, ww // 2), max(1, hh // 2)
    if cube:
        size *= 6
    return b"DDS " + bytes(hdr) + bytes((i * 7) & 0xFF for i in range(size))


def test_hash_matches_bethesda():
    assert writer.bs_hash("materials\\actors\\character\\humanhair") == 0xBBB8F930
    assert writer.bs_hash("hairlong_lgrad_1bit") == 0x47E238CA


def test_gnrl_roundtrip_and_hashes():
    files = [("meshes\\test\\a.nif", b"x" * 500), ("sound\\fx\\b.xwm", b"y" * 100)]
    data = writer.write_gnrl(files)
    assert data[4:8] == struct.pack("<I", 1)
    got = {n.replace("/", "\\"): (nh, dh, raw) for n, _e, nh, dh, raw in writer.read_entries(data)}
    for name, raw in files:
        d, f = name.rsplit("\\", 1)
        nh, dh, r = got[name]
        assert r == raw
        assert nh == writer.bs_hash(f.rsplit(".", 1)[0]) and dh == writer.bs_hash(d)
    back = {f.name.replace("/", "\\"): f.data for f in archive.read_archive(data)}
    assert back == dict(files)


def test_legacy_gnrl_writer_emits_native_lookup_hashes():
    name = "Meshes/CreationClub/BGSFO4115/PowerArmor/CharacterAssets/Mods/PA_X02_Body_TESLA.nif"
    raw = b"tesla mesh payload" * 80
    data = archive.write_archive_gnrl([archive.Ba2File(name, raw)])
    entries = list(writer.read_entries(data))
    assert len(entries) == 1
    path, extension, name_hash, directory_hash, payload = entries[0]
    assert path.replace("\\", "/").lower() == name.lower()
    assert extension.rstrip(b"\0") == b"nif"
    assert name_hash == writer.bs_hash("pa_x02_body_tesla")
    assert directory_hash == writer.bs_hash("meshes\\creationclub\\bgsfo4115\\powerarmor\\characterassets\\mods")
    assert payload == raw


def test_dx10_roundtrip_chunks_and_cubemap():
    big = _dds(1024, 1024, 11)
    small = _dds(64, 64, 7, b"DXT5")
    cube = _dds(128, 128, 8, b"DXT5", cube=True)
    files = [("textures\\t\\big_d.dds", big), ("textures\\t\\small_d.dds", small), ("textures\\shared\\cubemaps\\c_e.dds", cube)]
    data = writer.write_dx10(files)
    entries = {}
    m, v, t, n, no = struct.unpack_from("<4sI4sIQ", data, 0)
    e = 24
    for _ in range(n):
        cc = data[e + 13]
        flags = data[e + 22]
        entries.setdefault("cc", []).append((cc, flags))
        e += 24 + cc * 24
    assert sorted(entries["cc"]) == sorted([(3, 0), (1, 0), (1, 1)])
    back = {f.name.replace("/", "\\"): f.data for f in archive.read_archive(data)}
    for name, raw in files:
        assert back[name][128:] == raw[128:], name
        info = writer.dds_info(back[name])
        assert info["cube"] == (1 if name.endswith("c_e.dds") else 0)
        assert writer.dds_info(raw)["format"] == info["format"]


if __name__ == "__main__":
    test_hash_matches_bethesda()
    test_gnrl_roundtrip_and_hashes()
    test_legacy_gnrl_writer_emits_native_lookup_hashes()
    test_dx10_roundtrip_chunks_and_cubemap()
    print("ALL BA2 WRITER TESTS PASSED")
