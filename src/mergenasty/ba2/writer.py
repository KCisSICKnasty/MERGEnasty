"""
Fallout 4 BA2 writers (archive version 1) for both GNRL (general) and DX10
(texture) archives.

Layouts cross-checked against two independent sources: xEdit's
Core/wbBSArchive.pas (BSArch's packer: entry layout, chunk rules, the
4-chunk engine limit, cubemaps never chunked, 512x512 single-mip chunk
threshold) and real Bethesda-format archives shipped with Necessity 1.6.3
(every name/dir hash, entry flag word and 0xBAADF00D tail byte-matched).

The engine looks files up by (name hash, extension, directory hash), so the
hashes are not optional: an archive written with zeroed hashes reads fine in
archive tools (they use the name table) but its files are never found by the
game. Hash = Bethesda CRC32 (reflected 0xEDB88320, initial value 0, no final
XOR) of the lower-cased, backslash-separated directory and of the file stem
without extension -- verified against 772 entries of real archives.
"""
from __future__ import annotations

import os
import struct
import zlib
from typing import Dict, List, Optional, Tuple

MAGIC = b"BTDX"
TAIL = 0xBAADF00D
MAX_CHUNKS = 4
SINGLE_MIP_CHUNK = 512

_CRC = []
for _i in range(256):
    _c = _i
    for _ in range(8):
        _c = (_c >> 1) ^ 0xEDB88320 if _c & 1 else _c >> 1
    _CRC.append(_c)


def bs_hash(text: str) -> int:
    r = 0
    for b in text.lower().replace("/", "\\").encode("cp1252", "replace"):
        r = (r >> 8) ^ _CRC[(r ^ b) & 0xFF]
    return r


def _split_name(name: str) -> Tuple[str, str, str]:
    n = name.replace("/", "\\").strip("\\")
    if "\\" in n:
        d, f = n.rsplit("\\", 1)
    else:
        d, f = "", n
    if "." in f:
        stem, ext = f.rsplit(".", 1)
    else:
        stem, ext = f, ""
    return d, stem, ext


def _ext4(ext: str) -> bytes:
    return ext.lower().encode("ascii", "replace")[:4].ljust(4, b"\x00")


def write_gnrl(files: List[Tuple[str, bytes]], compress: bool = True) -> bytes:
    """files: (archive path relative to Data, raw bytes). Sounds (.xwm/.wav/
    .fuz) are stored uncompressed, matching Archive2's behaviour."""
    files = sorted(files, key=lambda x: x[0].lower().replace("/", "\\"))
    n = len(files)
    data_start = 24 + n * 36
    entries = bytearray()
    body = bytearray()
    names = bytearray()
    off = data_start
    for name, raw in files:
        d, stem, ext = _split_name(name)
        packed = b""
        if compress and ext.lower() not in ("xwm", "wav", "fuz", "lip") and len(raw) > 32:
            p = zlib.compress(raw, 9)
            if len(p) < len(raw):
                packed = p
        blob = packed if packed else raw
        entries += struct.pack("<I4sIBBHQIII", bs_hash(stem), _ext4(ext), bs_hash(d), 0, 1, 16,
                               off, len(packed), len(raw), TAIL)
        body += blob
        off += len(blob)
        nb = name.replace("\\", "/").encode("cp1252", "replace")
        names += struct.pack("<H", len(nb)) + nb
    return MAGIC + struct.pack("<I4sIQ", 1, b"GNRL", n, off) + bytes(entries) + bytes(body) + bytes(names)


_FOURCC_DXGI = {b"DXT1": 71, b"DXT3": 74, b"DXT5": 77, b"ATI1": 80, b"BC4U": 80, b"BC4S": 81,
                b"ATI2": 83, b"BC5U": 83, b"BC5S": 84}
_BPP = {71: 4, 72: 4, 80: 4, 81: 4, 74: 8, 75: 8, 77: 8, 78: 8, 83: 8, 84: 8, 95: 8, 96: 8,
        98: 8, 99: 8, 87: 32, 88: 32, 91: 32, 28: 32, 29: 32, 61: 8, 49: 16, 85: 16, 86: 16, 56: 16, 10: 64, 2: 128}


class DdsError(Exception):
    pass


def dds_info(data: bytes) -> Dict[str, int]:
    if len(data) < 128 or data[:4] != b"DDS ":
        raise DdsError("not a DDS file")
    height, width = struct.unpack_from("<II", data, 12)
    mips = struct.unpack_from("<I", data, 28)[0] or 1
    pf_flags, fourcc, bitcount, rm, gm, bm, am = struct.unpack_from("<I4sIIIII", data, 80)
    caps2 = struct.unpack_from("<I", data, 112)[0]
    header = 128
    cube = bool(caps2 & 0x200)
    if pf_flags & 0x4:
        if fourcc == b"DX10":
            fmt, dim, misc = struct.unpack_from("<III", data, 128)
            header = 148
            cube = cube or bool(misc & 0x4)
        elif fourcc in _FOURCC_DXGI:
            fmt = _FOURCC_DXGI[fourcc]
        else:
            raise DdsError(f"unsupported FourCC {fourcc!r}")
    elif pf_flags & 0x40 or pf_flags & 0x20000 or pf_flags & 0x2:
        if bitcount == 32:
            if (rm, gm, bm) == (0xFF0000, 0xFF00, 0xFF):
                fmt = 87 if (am or pf_flags & 0x1) else 88
            elif (rm, gm, bm) == (0xFF, 0xFF00, 0xFF0000):
                fmt = 28
            else:
                raise DdsError("unsupported 32-bit channel masks")
        elif bitcount == 8:
            fmt = 61
        elif bitcount == 16 and gm == 0xFF00:
            fmt = 49
        else:
            raise DdsError(f"unsupported uncompressed {bitcount}-bit layout")
    else:
        raise DdsError("unrecognised DDS pixel format")
    if fmt not in _BPP:
        raise DdsError(f"DXGI format {fmt} has no known bit depth")
    return {"width": width, "height": height, "mips": mips, "format": fmt, "header": header, "cube": int(cube)}


def _chunk_count(w: int, h: int, mips: int) -> int:
    n = 1
    while n < mips and n < MAX_CHUNKS and w >= SINGLE_MIP_CHUNK and h >= SINGLE_MIP_CHUNK:
        n += 1
        w //= 2
        h //= 2
    return n


def write_dx10(files: List[Tuple[str, bytes]], compress: bool = True) -> bytes:
    files = sorted(files, key=lambda x: x[0].lower().replace("/", "\\"))
    prepared = []
    for name, raw in files:
        info = dds_info(raw)
        n_chunks = 1 if info["cube"] else _chunk_count(info["width"], info["height"], info["mips"])
        off = info["header"]
        mip_size = (info["width"] * info["height"] * _BPP[info["format"]]) >> 3
        chunks = []
        for i in range(n_chunks):
            if i == n_chunks - 1:
                part = raw[off:]
                end = info["mips"] - 1
            else:
                part = raw[off:off + mip_size]
                end = i
            chunks.append((part, i, end))
            off += len(part)
            mip_size //= 4
        prepared.append((name, info, chunks))
    entry_bytes = sum(24 + 24 * len(c) for _, _, c in prepared)
    off = 24 + entry_bytes
    entries = bytearray()
    body = bytearray()
    names = bytearray()
    for name, info, chunks in prepared:
        d, stem, ext = _split_name(name)
        entries += struct.pack("<I4sIBBHHHBBBB", bs_hash(stem), _ext4(ext), bs_hash(d), 0, len(chunks), 24,
                               info["height"], info["width"], min(info["mips"], 255), info["format"],
                               1 if info["cube"] else 0, 8)
        for part, start, end in chunks:
            packed = b""
            if compress:
                p = zlib.compress(part, 9)
                if len(p) < len(part):
                    packed = p
            blob = packed if packed else part
            entries += struct.pack("<QIIHHI", off, len(packed), len(part), start, end, TAIL)
            body += blob
            off += len(blob)
        nb = name.replace("/", "\\").encode("cp1252", "replace")
        names += struct.pack("<H", len(nb)) + nb
    return MAGIC + struct.pack("<I4sIQ", 1, b"DX10", len(prepared), off) + bytes(entries) + bytes(body) + bytes(names)


def read_entries(data: bytes):
    """Minimal reader used for verification: yields (name, ext, name_hash,
    dir_hash, payload_bytes) with DX10 payloads reassembled to chunk data
    (no DDS header)."""
    magic, ver, kind, n, names_off = struct.unpack_from("<4sI4sIQ", data, 0)
    o = names_off
    names = []
    for _ in range(n):
        ln = struct.unpack_from("<H", data, o)[0]
        names.append(data[o + 2:o + 2 + ln].decode("cp1252"))
        o += 2 + ln
    e = 24
    for i in range(n):
        nh, ext, dh = struct.unpack_from("<I4sI", data, e)
        if kind == b"GNRL":
            _m, _c, _s, off, packed, size, _t = struct.unpack_from("<BBHQIII", data, e + 12)
            raw = zlib.decompress(data[off:off + packed]) if packed else data[off:off + size]
            e += 36
            yield names[i], ext, nh, dh, raw
        else:
            cc = data[e + 13]
            e += 24
            parts = []
            for _ in range(cc):
                off, packed, size, _a, _b, _t = struct.unpack_from("<QIIHHI", data, e)
                parts.append(zlib.decompress(data[off:off + packed]) if packed else data[off:off + size])
                e += 24
            yield names[i], ext, nh, dh, b"".join(parts)


def _stream_out(out_path, kind, n, entries_blob, body_path, names_blob):
    import shutil
    with open(out_path, "wb") as out:
        body_size = os.path.getsize(body_path)
        out.write(MAGIC + struct.pack("<I4sIQ", 1, kind, n, 24 + len(entries_blob) + body_size))
        out.write(entries_blob)
        with open(body_path, "rb") as body:
            shutil.copyfileobj(body, out, 16 << 20)
        out.write(names_blob)


def write_dx10_stream(names: List[str], loader, out_path: str, compress: bool = True) -> int:
    """Same output as write_dx10, but reads one texture at a time through
    loader(name) and spools compressed chunks to a temp file, so archives
    of several GB build in a small, constant amount of memory."""
    import tempfile
    names = sorted(names, key=lambda x: x.lower().replace("/", "\\"))
    plan = []
    tmp = tempfile.NamedTemporaryFile(delete=False, dir=os.path.dirname(os.path.abspath(out_path)), suffix=".body")
    try:
        rel = 0
        for name in names:
            raw = loader(name)
            info = dds_info(raw)
            n_chunks = 1 if info["cube"] else _chunk_count(info["width"], info["height"], info["mips"])
            off = info["header"]
            mip_size = (info["width"] * info["height"] * _BPP[info["format"]]) >> 3
            chunks = []
            for i in range(n_chunks):
                if i == n_chunks - 1:
                    part = raw[off:]
                    end = info["mips"] - 1
                else:
                    part = raw[off:off + mip_size]
                    end = i
                off += len(part)
                mip_size //= 4
                packed = b""
                if compress:
                    p = zlib.compress(part, 9)
                    if len(p) < len(part):
                        packed = p
                blob = packed if packed else part
                tmp.write(blob)
                chunks.append((rel, len(packed), len(part), i, end))
                rel += len(blob)
            plan.append((name, info, chunks))
        tmp.close()
        entry_bytes = sum(24 + 24 * len(c) for _, _, c in plan)
        base = 24 + entry_bytes
        entries = bytearray()
        names_blob = bytearray()
        for name, info, chunks in plan:
            d, stem, ext = _split_name(name)
            entries += struct.pack("<I4sIBBHHHBBBB", bs_hash(stem), _ext4(ext), bs_hash(d), 0, len(chunks), 24,
                                   info["height"], info["width"], min(info["mips"], 255), info["format"],
                                   1 if info["cube"] else 0, 8)
            for rel_off, packed_len, size, start, end in chunks:
                entries += struct.pack("<QIIHHI", base + rel_off, packed_len, size, start, end, TAIL)
            nb = name.replace("/", "\\").encode("cp1252", "replace")
            names_blob += struct.pack("<H", len(nb)) + nb
        _stream_out(out_path, b"DX10", len(plan), bytes(entries), tmp.name, bytes(names_blob))
        return len(plan)
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
