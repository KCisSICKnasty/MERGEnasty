"""
Regression test: DX10 BA2 textures in a DXGI format the legacy DDS header
can't describe used to be written with an all-zero pixel format, which
Fallout 4 renders as a missing (purple) texture. FaceGen tint textures
(B8G8R8X8, DXGI 88) hit exactly this.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mergenasty.ba2.archive import _build_dds


def _pf(dds):
    psz, flags, fourcc, bits, r, g, b, a = struct.unpack_from("<2I4s5I", dds, 76)
    return flags, fourcc, bits, r, g, b, a


def _chunk(raw):
    return [(0, 0, len(raw), 0, 0, 0)], raw


def test_bgrx():
    raw = b"\x10\x20\x30\xff" * 16
    chunks, data = _chunk(raw)
    dds = _build_dds(4, 4, 1, 88, chunks, data)
    flags, fourcc, bits, r, g, b, a = _pf(dds)
    assert flags == 0x40, hex(flags)
    assert bits == 32 and (r, g, b, a) == (0x00FF0000, 0x0000FF00, 0x000000FF, 0)
    assert dds[128:] == raw
    assert struct.unpack_from("<I", dds, 20)[0] == 16


def test_unknown_format_gets_dx10_header():
    raw = b"\x00" * 8
    chunks, data = _chunk(raw)
    dds = _build_dds(4, 4, 1, 80, chunks, data)
    flags, fourcc, *_ = _pf(dds)
    assert fourcc == b"DX10"
    assert struct.unpack_from("<I", dds, 128)[0] == 80
    assert dds[148:] == raw


def test_known_formats_unchanged():
    raw = b"\x00" * 8
    chunks, data = _chunk(raw)
    for fmt, cc in ((71, b"DXT1"), (77, b"DXT5"), (83, b"ATI2")):
        flags, fourcc, *_ = _pf(_build_dds(4, 4, 1, fmt, chunks, data))
        assert fourcc == cc
    flags, fourcc, bits, r, g, b, a = _pf(_build_dds(4, 4, 1, 87, chunks, data))
    assert flags == 0x41 and a == 0xFF000000


def test_header_layout_matches_dds_spec():
    raw = b"\x00" * 8
    chunks, data = _chunk(raw)
    dds = _build_dds(4, 4, 1, 71, chunks, data)
    assert dds[:4] == b"DDS " and struct.unpack_from("<I", dds, 4)[0] == 124
    assert struct.unpack_from("<I", dds, 76)[0] == 32
    assert dds[84:88] == b"DXT1"
    assert struct.unpack_from("<I", dds, 108)[0] & 0x1000


def test_cubemap_dx10_misc_flag():
    raw = b"\x00" * 8
    chunks, data = _chunk(raw)
    dds = _build_dds(4, 4, 1, 98, chunks, data, cubemap=True)
    assert struct.unpack_from("<I", dds, 112)[0] & 0x200
    assert struct.unpack_from("<I", dds, 136)[0] == 0x4


if __name__ == "__main__":
    test_bgrx()
    test_unknown_format_gets_dx10_header()
    test_known_formats_unchanged()
    test_header_layout_matches_dds_spec()
    test_cubemap_dx10_misc_flag()
    print("ALL DDS PIXEL-FORMAT TESTS PASSED")
