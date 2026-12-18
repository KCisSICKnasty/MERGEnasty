"""
Fallout 4 .ba2 (BTDX) archive reader/writer. Pure stdlib (struct + zlib).

Format (validated against real game/mod .ba2 files during development):

  Header (24 bytes):
    magic          4s = b'BTDX'
    version        u32   (1 = classic/original; later game updates introduced
                          7/8 using the same FO4 entry layouts. We always
                          *write* version 1, matching what
                          the community's "BA2 Archive Version Patcher" tool
                          is used for, since that's the widely-compatible
                          target format.)
    type           4s    b'GNRL' (general files) or b'DX10' (textures)
    file_count     u32
    names_offset   u64   offset from start of file to the name table

  GNRL file entry (36 bytes each, right after the header, file_count of them):
    name_hash      u32
    ext            4s    (extension without the dot, space-padded... in
                          practice always exactly 4 ascii chars)
    dir_hash       u32
    unknown0       u32
    offset         u64   absolute offset of this file's data
    packed_size    u32   0 if stored uncompressed
    unpacked_size  u32
    unknown1       u32

  DX10 file header (24 bytes) + chunk table:
    name_hash      u32
    ext            4s
    dir_hash       u32
    unknown0       u8
    chunk_count    u8
    chunk_hdr_size u16
    height         u16
    width          u16
    mip_count      u8
    pixel_format   u8
    unknown1       u16
    -- then chunk_count chunks (24 bytes each):
    offset         u64
    packed_size    u32   0 if uncompressed
    unpacked_size  u32
    start_mip      u16
    end_mip        u16
    unknown0       u32

  Name table: one entry per file, in file order: u16 length, then that many
  bytes (no null terminator).

FO4 versions 1, 7 and 8 use 36-byte GNRL entries and the same DX10 tables.
Version 8 alone is not evidence of archive corruption. Our writer emits
version 1 for compatibility; the reader accepts all three FO4 versions.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from typing import Dict, List, Optional

MAGIC = b"BTDX"

_HEADER = struct.Struct("<4sI4sIQ")
_GNRL_ENTRY_V1 = struct.Struct("<I4sIIQIII")
_GNRL_ENTRY_V78 = struct.Struct("<I4sIIQIII")
_DX10_HEADER = struct.Struct("<I4sIBBHHHBBH")
_DX10_CHUNK = struct.Struct("<QIIHHI")


class Ba2Error(Exception):
    pass


@dataclass
class Ba2File:
    name: str
    data: bytes


def _read_name_table(buf: bytes, offset: int, count: int) -> List[str]:
    names = []
    off = offset
    for _ in range(count):
        (length,) = struct.unpack_from("<H", buf, off)
        off += 2
        raw = buf[off:off + length]
        off += length
        names.append(raw.decode("cp1252", "replace"))
    return names


def read_archive(data: bytes) -> List[Ba2File]:
    if len(data) < 24 or data[0:4] != MAGIC:
        raise Ba2Error("not a BTDX (.ba2) archive")
    magic, version, atype, file_count, names_offset = _HEADER.unpack_from(data, 0)
    names = _read_name_table(data, names_offset, file_count)

    files: List[Ba2File] = []
    if atype == b"GNRL":
        entry_struct = _GNRL_ENTRY_V1 if version <= 2 else _GNRL_ENTRY_V78
        off = 24
        for i in range(file_count):
            fields = entry_struct.unpack_from(data, off)
            off += entry_struct.size
            offset, packed_size, unpacked_size = fields[4], fields[5], fields[6]
            if packed_size > 0:
                raw = zlib.decompress(data[offset:offset + packed_size])
            else:
                raw = data[offset:offset + unpacked_size]
            files.append(Ba2File(names[i], raw))
    elif atype == b"DX10":
        off = 24
        for i in range(file_count):
            fields = _DX10_HEADER.unpack_from(data, off)
            off += _DX10_HEADER.size
            (_hash, ext, _dirhash, _unk0, chunk_count, chunk_hdr_size,
             height, width, mip_count, pixel_format, _unk1) = fields
            chunks = []
            for _c in range(chunk_count):
                chunk = _DX10_CHUNK.unpack_from(data, off)
                off += _DX10_CHUNK.size
                chunks.append(chunk)
            body = _build_dds(height, width, mip_count, pixel_format, chunks, data, cubemap=bool(_unk1 & 0x1))
            files.append(Ba2File(names[i], body))
    else:
        raise Ba2Error(f"unsupported BA2 type {atype!r} (only GNRL/DX10 are supported)")
    return files


_BC1 = 71
_BC2 = 74
_BC3 = 77
_BC5 = 83
_BC7 = 98
_BC7_SRGB = 99
_B8G8R8A8 = 87
_B8G8R8X8 = 88
_R8 = 61

_DDPF_ALPHAPIXELS = 0x1
_DDPF_FOURCC = 0x4
_DDPF_RGB = 0x40


def _fourcc(s: bytes) -> int:
    return s[0] | (s[1] << 8) | (s[2] << 16) | (s[3] << 24)


def _build_dds(height, width, mip_count, pixel_format, chunks, filedata, cubemap: bool = False) -> bytes:
    """Rebuilds a standard DDS file (header + pixel data) from a DX10 BA2
    texture chunk table. We never decode/re-encode pixels -- chunk bytes are
    relocated verbatim -- but the DDS_HEADER/DX10 header fields need to be
    correct or the file won't be recognized as the right format when it's
    used as a loose texture."""
    flags = 0x1 | 0x2 | 0x4 | 0x1000 | 0x20000
    caps = 0x1000 | 0x400000 if mip_count > 1 else 0x1000
    if mip_count > 1 or True:
        caps |= 0x8

    ddspf_flags = 0
    fourcc = 0
    rgb_bit_count = 0
    r_mask = g_mask = b_mask = a_mask = 0
    pitch_or_linear = 0
    needs_dx10 = False

    if pixel_format in (_BC1, _BC2, _BC3, _BC5, _BC7, _BC7_SRGB):
        ddspf_flags = _DDPF_FOURCC
        if pixel_format == _BC1:
            fourcc = _fourcc(b"DXT1")
            pitch_or_linear = (width * height) // 2
        elif pixel_format == _BC2:
            fourcc = _fourcc(b"DXT3")
            pitch_or_linear = width * height
        elif pixel_format == _BC3:
            fourcc = _fourcc(b"DXT5")
            pitch_or_linear = width * height
        elif pixel_format == _BC5:
            fourcc = _fourcc(b"ATI2")
            pitch_or_linear = width * height
        else:
            fourcc = _fourcc(b"DX10")
            pitch_or_linear = width * height
            needs_dx10 = True
    elif pixel_format == _B8G8R8A8:
        ddspf_flags = _DDPF_ALPHAPIXELS | _DDPF_RGB
        rgb_bit_count = 32
        a_mask, r_mask, g_mask, b_mask = 0xFF000000, 0x00FF0000, 0x0000FF00, 0x000000FF
        pitch_or_linear = width * 4
        flags |= 0x8
    elif pixel_format == _B8G8R8X8:
        ddspf_flags = _DDPF_RGB
        rgb_bit_count = 32
        r_mask, g_mask, b_mask = 0x00FF0000, 0x0000FF00, 0x000000FF
        pitch_or_linear = width * 4
        flags |= 0x8
    elif pixel_format == _R8:
        ddspf_flags = _DDPF_RGB
        rgb_bit_count = 8
        r_mask = 0x000000FF
        pitch_or_linear = width
        flags |= 0x8
    else:
        ddspf_flags = _DDPF_FOURCC
        fourcc = _fourcc(b"DX10")
        pitch_or_linear = width * height
        needs_dx10 = True
    if not (flags & 0x8):
        flags |= 0x80000

    header = bytearray(124)
    struct.pack_into("<I", header, 0, 124)
    struct.pack_into("<I", header, 4, flags)
    struct.pack_into("<I", header, 8, height)
    struct.pack_into("<I", header, 12, width)
    struct.pack_into("<I", header, 16, pitch_or_linear)
    struct.pack_into("<I", header, 24, max(mip_count, 1))
    ddspf_off = 72
    struct.pack_into("<I", header, ddspf_off + 0, 32)
    struct.pack_into("<I", header, ddspf_off + 4, ddspf_flags)
    struct.pack_into("<I", header, ddspf_off + 8, fourcc)
    struct.pack_into("<I", header, ddspf_off + 12, rgb_bit_count)
    struct.pack_into("<I", header, ddspf_off + 16, r_mask)
    struct.pack_into("<I", header, ddspf_off + 20, g_mask)
    struct.pack_into("<I", header, ddspf_off + 24, b_mask)
    struct.pack_into("<I", header, ddspf_off + 28, a_mask)
    struct.pack_into("<I", header, 104, caps)
    if cubemap:
        struct.pack_into("<I", header, 104, caps | 0x8)
        struct.pack_into("<I", header, 108, 0x200 | 0xFC00)

    out = bytearray()
    out += b"DDS "
    out += bytes(header)
    if needs_dx10:
        dx10 = struct.pack("<IIIII", pixel_format, 3, 0x4 if cubemap else 0, 1, 0)
        out += dx10
    for (offset, packed_size, unpacked_size, start_mip, end_mip, _unk) in chunks:
        if packed_size > 0:
            out += zlib.decompress(filedata[offset:offset + packed_size])
        else:
            out += filedata[offset:offset + unpacked_size]
    return bytes(out)


def write_archive_gnrl(files: List[Ba2File], compress: bool = True) -> bytes:
    """Writes a version-1 GNRL (general) archive -- suitable for meshes,
    sounds, scripts, strings, and any other non-DX10-texture asset."""
    from .writer import write_gnrl
    return write_gnrl([(entry.name, entry.data) for entry in files], compress=compress)


def patch_archive_version(data: bytes, new_version: int = 1) -> bytes:
    """Patches only the 4-byte version field in a BA2 header in place."""
    if len(data) < 8 or data[0:4] != MAGIC:
        raise Ba2Error("not a BTDX (.ba2) archive")
    out = bytearray(data)
    struct.pack_into("<I", out, 4, new_version)
    return bytes(out)


def archive_type_and_version(data: bytes):
    magic, version, atype, file_count, names_offset = _HEADER.unpack_from(data, 0)
    return atype.decode("ascii", "replace"), version, file_count
