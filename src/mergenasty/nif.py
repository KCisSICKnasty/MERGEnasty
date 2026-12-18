from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple


class NifError(Exception):
    pass


@dataclass
class NifLayout:
    block_types: List[str]
    block_type_index: List[int]
    sizes_offset: int
    block_sizes: List[int]
    data_start: int
    footer_offset: int


def _short_string(data: bytes, off: int) -> int:
    n = data[off]
    return off + 1 + n


def _sized_string(data: bytes, off: int) -> Tuple[str, int]:
    (n,) = struct.unpack_from("<I", data, off)
    off += 4
    if off + n > len(data):
        raise NifError("sized string runs past end of file")
    return data[off:off + n].decode("latin-1"), off + n


def parse_layout(data: bytes) -> NifLayout:
    nl = data.find(b"\n", 0, 64)
    if nl < 0 or not data.startswith(b"Gamebryo File Format"):
        raise NifError("not a Gamebryo NIF")
    off = nl + 1
    try:
        version, endian, user_version, num_blocks = struct.unpack_from("<IBII", data, off)
        off += 13
        if version != 0x14020007 or endian != 1:
            raise NifError(f"unsupported NIF version 0x{version:08X}")
        (bs_version,) = struct.unpack_from("<I", data, off)
        off += 4
        off = _short_string(data, off)
        if bs_version > 130:
            off += 4
        off = _short_string(data, off)
        off = _short_string(data, off)
        if bs_version >= 103:
            off = _short_string(data, off)
        (num_types,) = struct.unpack_from("<H", data, off)
        off += 2
        block_types = []
        for _ in range(num_types):
            s, off = _sized_string(data, off)
            block_types.append(s)
        block_type_index = list(struct.unpack_from(f"<{num_blocks}H", data, off))
        off += 2 * num_blocks
        sizes_offset = off
        block_sizes = list(struct.unpack_from(f"<{num_blocks}I", data, off))
        off += 4 * num_blocks
        (num_strings, _max_len) = struct.unpack_from("<II", data, off)
        off += 8
        for _ in range(num_strings):
            _s, off = _sized_string(data, off)
        (num_groups,) = struct.unpack_from("<I", data, off)
        off += 4 + 4 * num_groups
    except struct.error as e:
        raise NifError(f"truncated NIF header: {e}")
    data_start = off
    footer_offset = data_start + sum(block_sizes)
    if footer_offset > len(data):
        raise NifError("block sizes exceed file length")
    for t in block_type_index:
        if (t & 0x7FFF) >= len(block_types):
            raise NifError("block type index out of range")
    return NifLayout(block_types, block_type_index, sizes_offset, block_sizes, data_start, footer_offset)


def _rewrite_texture_set(block: bytes, fn: Callable[[str], str]) -> Tuple[bytes, int]:
    (count,) = struct.unpack_from("<i", block, 0)
    if count < 0 or count > 64:
        raise NifError("implausible BSShaderTextureSet texture count")
    off = 4
    out = bytearray(block[:4])
    changed = 0
    for _ in range(count):
        s, off = _sized_string(block, off)
        new = fn(s)
        if new != s:
            changed += 1
        enc = new.encode("latin-1")
        out += struct.pack("<I", len(enc)) + enc
    if off != len(block):
        raise NifError("BSShaderTextureSet block has trailing data")
    return bytes(out), changed


def texture_paths(data: bytes) -> List[str]:
    layout = parse_layout(data)
    found = []
    pos = layout.data_start
    for i, size in enumerate(layout.block_sizes):
        if layout.block_types[layout.block_type_index[i] & 0x7FFF] == "BSShaderTextureSet":
            block = data[pos:pos + size]
            (count,) = struct.unpack_from("<i", block, 0)
            off = 4
            for _ in range(count):
                s, off = _sized_string(block, off)
                found.append(s)
        pos += size
    return found


def rewrite_texture_paths(data: bytes, fn: Callable[[str], str]) -> Tuple[bytes, int]:
    layout = parse_layout(data)
    pos = layout.data_start
    blocks: List[bytes] = []
    new_sizes: List[int] = []
    changed = 0
    for i, size in enumerate(layout.block_sizes):
        block = data[pos:pos + size]
        pos += size
        if layout.block_types[layout.block_type_index[i] & 0x7FFF] == "BSShaderTextureSet":
            block, n = _rewrite_texture_set(block, fn)
            changed += n
        blocks.append(block)
        new_sizes.append(len(block))
    if not changed:
        return data, 0
    out = bytearray(data[:layout.sizes_offset])
    out += struct.pack(f"<{len(new_sizes)}I", *new_sizes)
    out += data[layout.sizes_offset + 4 * len(new_sizes):layout.data_start]
    for b in blocks:
        out += b
    out += data[layout.footer_offset:]
    result = bytes(out)
    check = parse_layout(result)
    if check.footer_offset + (len(data) - layout.footer_offset) != len(result):
        raise NifError("rewritten NIF failed size validation")
    return result, changed
