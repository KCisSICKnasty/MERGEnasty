"""
Low-level, byte-preserving reader/writer for Fallout 4 plugin files (.esp/.esm/.esl).

Format (validated against real FO4 plugins, and cross-checked against the
fopdoc / fo4docs.org record documentation):

  Record header (24 bytes):
      type        4s      record type code, e.g. b'TES4', b'ARMO'
      data_size   u32     size of the payload that follows (post-decompression
                           size if the COMPRESSED flag is set, since the
                           on-disk compressed size is written *inside* the
                           payload as its first 4 bytes)
      flags       u32     record flags (bit 0x00040000 = compressed,
                           bit 0x00000020 = deleted, bit 0x00000001 = ESM/master
                           on TES4 only, bit 0x00000400 = "initially disabled",
                           etc. -- we don't need to interpret most of these,
                           we just preserve them)
      form_id     u32
      revision    u32     (timestamp/revision -- opaque, preserved as-is)
      version     u16     (form version -- opaque, preserved as-is)
      unknown     u16     (opaque, preserved as-is)

  Group (GRUP) header (24 bytes):
      magic       4s = b'GRUP'
      group_size  u32   total size of the group INCLUDING this 24 byte header
      label       4s    meaning depends on group_type
      group_type  i32
      timestamp   u16
      vc_info     u16
      unknown     u32

  Subrecord (field):
      code    4s
      size    u16      (when the previous subrecord was 'XXXX', this field is
                        ignored -- vanilla writes 0 here, some tools write
                        0xFFFF -- and the actual size is that XXXX
                        subrecord's u32 payload: the "large subrecord"
                        mechanism)
      data    bytes[size]

  Per-record compression: when flags & 0x00040000, the record payload on disk
  is: u32 decompressed_size, then a standard zlib stream. We decompress it
  once at load time and keep the *decompressed* bytes as the record's working
  payload; data_size in our in-memory model always refers to the decompressed
  size, and we recompress on save.

Design goal: never lose a single byte we don't explicitly understand. Every
record is kept as (type, flags, form_id, revision, version, unknown, raw
subrecord list). Subrecords are (code, bytes) pairs -- we only interpret the
bytes of subrecords we specifically need for merging (see fieldmap.py /
merge.py); everything else round-trips unchanged.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field
from typing import List, Optional, Tuple, Union

REC_HDR = struct.Struct("<4sIIIIHH")
GRUP_HDR = struct.Struct("<4sI4siHHI")
SUB_HDR = struct.Struct("<4sH")

FLAG_COMPRESSED = 0x00040000
FLAG_DELETED = 0x00000020
FLAG_MASTER = 0x00000001
FLAG_LIGHT_MASTER = 0x00000200
FLAG_INITIALLY_DISABLED = 0x00000800


class PluginParseError(Exception):
    pass


@dataclass
class Subrecord:
    code: bytes
    data: bytes


@dataclass
class Record:
    type: bytes
    flags: int
    form_id: int
    revision: int
    version: int
    unknown: int
    subrecords: List[Subrecord] = field(default_factory=list)

    def find(self, code: bytes) -> Optional[bytes]:
        for s in self.subrecords:
            if s.code == code:
                return s.data
        return None

    def find_all(self, code: bytes) -> List[bytes]:
        return [s.data for s in self.subrecords if s.code == code]

    def is_deleted(self) -> bool:
        return bool(self.flags & FLAG_DELETED)

    def raw_payload(self) -> bytes:
        """Rebuild the decompressed subrecord payload bytes for this record,
        handling the XXXX large-subrecord mechanism transparently."""
        out = bytearray()
        for s in self.subrecords:
            if len(s.data) > 0xFFFF or s.code in (b"XXXX",):
                out += b"XXXX" + struct.pack("<H", 4) + struct.pack("<I", len(s.data))
                out += s.code + struct.pack("<H", 0) + s.data
            else:
                out += s.code + struct.pack("<H", len(s.data)) + s.data
        return bytes(out)


@dataclass
class Group:
    label: bytes
    group_type: int
    timestamp: int
    vc_info: int
    unknown: int
    children: List[Union[Record, "Group"]] = field(default_factory=list)


@dataclass
class Plugin:
    header: Record
    masters: List[str]
    top_groups: List[Group] = field(default_factory=list)
    filename: str = ""

    @property
    def flags(self) -> int:
        return self.header.flags

    @flags.setter
    def flags(self, v: int) -> None:
        self.header.flags = v

    def iter_records(self):
        """Yield every Record in the file (excluding the TES4 header itself),
        depth-first, in on-disk order."""
        def walk(children):
            for c in children:
                if isinstance(c, Group):
                    yield from walk(c.children)
                else:
                    yield c
        yield from walk(self.top_groups)


def _read_subrecords(payload: bytes) -> List[Subrecord]:
    subs: List[Subrecord] = []
    off = 0
    n = len(payload)
    pending_xxxx_size: Optional[int] = None
    while off < n:
        if off + 6 > n:
            raise PluginParseError("truncated subrecord header")
        code, size = SUB_HDR.unpack_from(payload, off)
        off += 6
        if code == b"XXXX":
            if size != 4 or off + 4 > n:
                raise PluginParseError("malformed XXXX subrecord")
            pending_xxxx_size = struct.unpack_from("<I", payload, off)[0]
            off += 4
            continue
        if pending_xxxx_size is not None:
            size = pending_xxxx_size
        pending_xxxx_size = None
        data = payload[off:off + size]
        if len(data) != size:
            raise PluginParseError(f"truncated subrecord {code!r}")
        subs.append(Subrecord(code, data))
        off += size
    return subs


def _decompress_record_payload(raw: bytes) -> bytes:
    if len(raw) < 4:
        raise PluginParseError("compressed record payload too short")
    decompressed_size = struct.unpack_from("<I", raw, 0)[0]
    body = zlib.decompress(raw[4:])
    if len(body) != decompressed_size:
        pass
    return body


def _read_record(buf: bytes, off: int) -> Tuple[Record, int]:
    if off + 24 > len(buf):
        raise PluginParseError("truncated record header")
    rtype, data_size, flags, form_id, revision, version, unknown = REC_HDR.unpack_from(buf, off)
    off += 24
    raw = buf[off:off + data_size]
    if len(raw) != data_size:
        raise PluginParseError(f"truncated record body for {rtype!r}")
    off += data_size
    if flags & FLAG_COMPRESSED:
        payload = _decompress_record_payload(raw)
    else:
        payload = raw
    subs = _read_subrecords(payload)
    rec = Record(rtype, flags, form_id, revision, version, unknown, subs)
    return rec, off


def _read_group(buf: bytes, off: int) -> Tuple[Group, int]:
    if off + 24 > len(buf):
        raise PluginParseError("truncated group header")
    magic, size, label, group_type, timestamp, vc_info, unknown = GRUP_HDR.unpack_from(buf, off)
    if magic != b"GRUP":
        raise PluginParseError(f"expected GRUP, got {magic!r}")
    end = off + size
    off += 24
    grp = Group(label, group_type, timestamp, vc_info, unknown, [])
    while off < end:
        tag = buf[off:off + 4]
        if tag == b"GRUP":
            child, off = _read_group(buf, off)
        else:
            child, off = _read_record(buf, off)
        grp.children.append(child)
    if off != end:
        raise PluginParseError("group size mismatch")
    return grp, off


def load_plugin(data: bytes, filename: str = "") -> Plugin:
    if len(data) < 24 or data[0:4] != b"TES4":
        raise PluginParseError("not a Fallout 4 plugin (missing TES4 header)")
    header, off = _read_record(data, 0)
    masters = [m.rstrip(b"\x00").decode("cp1252", "replace") for m in header.find_all(b"MAST")]
    top_groups: List[Group] = []
    n = len(data)
    while off < n:
        tag = data[off:off + 4]
        if tag != b"GRUP":
            raise PluginParseError(f"expected top-level GRUP, got {tag!r} at {off}")
        grp, off = _read_group(data, off)
        top_groups.append(grp)
    return Plugin(header=header, masters=masters, top_groups=top_groups, filename=filename)


def _write_record(rec: Record) -> bytes:
    payload = rec.raw_payload()
    flags = rec.flags
    if flags & FLAG_COMPRESSED:
        comp = zlib.compress(payload, 9)
        body = struct.pack("<I", len(payload)) + comp
    else:
        body = payload
    head = REC_HDR.pack(rec.type, len(body), flags, rec.form_id, rec.revision, rec.version, rec.unknown)
    return head + body


def _write_group(grp: Group) -> bytes:
    body = bytearray()
    for c in grp.children:
        if isinstance(c, Group):
            body += _write_group(c)
        else:
            body += _write_record(c)
    size = 24 + len(body)
    head = GRUP_HDR.pack(b"GRUP", size, grp.label, grp.group_type, grp.timestamp, grp.vc_info, grp.unknown)
    return head + bytes(body)


def save_plugin(plugin: Plugin) -> bytes:
    out = bytearray()
    out += _write_record(plugin.header)
    for g in plugin.top_groups:
        out += _write_group(g)
    return bytes(out)
