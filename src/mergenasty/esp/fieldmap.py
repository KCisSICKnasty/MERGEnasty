"""
Known FormID-bearing subrecord layouts, used to fix up references when a
record they point to gets renumbered during a merge.

This is deliberately NOT a full per-record-type schema of every one of FO4's
~250 record types (that's what xEdit's own multi-thousand-line Pascal
definitions are for, and re-deriving them from scratch is not something we
can do safely from memory). Instead we implement, precisely and only, the
handful of *engine-level* structures that are byte-identical regardless of
which record type hosts them, plus a short, curated whitelist of the most
common single-FormID subrecords. Everything we are not sure about is left
untouched and instead reported by merge.py's post-merge scan so nothing is
silently corrupted.

fix_record() returns (new_data, understood): True when the subrecord was
parsed to its exact end, False when a known layout was tried and did not
fit (a VMAD that stops early lands in report.vmad_fragments_unverified),
and None when this module makes no claim. merge.py sends every None
subrecord through _validated_external_remap and, if nothing changed, the
post-merge stale-reference scan.

Handled with full confidence (engine-level, same layout everywhere):
  * VMAD          -- attached script + property block (see
                     fix_vmad_scripts). Object values use object format 2,
                     the only one FO4 writes: u16 unused, s16 alias, u32
                     FormID at +4 (format 1 keeps the FormID at +0). Struct
                     and Array-of-Struct properties are recursed into;
                     Variable and Array-of-Variable stop the parse there and
                     the rest is carried through untouched. The fragment
                     trailer is always carried through byte-for-byte; on
                     QUST it is fully parsed by fix_qust_vmad_trailer so the
                     alias objects (the quest's own FormID) and alias script
                     properties get remapped. Fragment script names are NOT
                     renamed anywhere, because VMAD stores them by name.
  * CTDA          -- condition, via ctda_formid_offsets: the comparison
                     value when flag 0x04 (use global) is set, param 1 and
                     param 2 when xEdit 4.1.5's function table
                     (fo4_ctda_functions.json) types them as forms, and the
                     reference when Run On is Reference. The table has gaps
                     (HasKeyword 560, GetInFaction 71 and GetStage 58 list
                     no FormID params), so merge.py also sends offsets 12,
                     16 and (with flag 0x04) 4 that the table didn't mark
                     through the existence-checked _validated_external_remap.
  * OBTS          -- object template combination, see fix_obts
  * XLKR (8 bytes)-- linked reference plus its keyword
  * KWDA          -- keyword array (paired with KSIZ count), used on dozens
                     of record types (ARMO, WEAP, MISC, FLOR, ...)
  * LNAM (on FLST)-- formlist member (one formid per occurrence)
  * LVLO          -- leveled list entry (see esp/merge.py deep-merge, which
                     calls into here for the embedded Reference field)
  * CNTO          -- container/inventory entry (Item formid + Count), used
                     on CONT (container contents) and NPC_ (starting
                     inventory) -- verified against UESP's Skyrim Mod File
                     Format/CONT page and Mutagen's Fallout4 ContainerEntry/
                     ContainerItem definitions, both agreeing on an 8-byte
                     FormID-then-Count layout

  * MODS / MO2S-MO5S (material swap, 4-byte MSWP FormID) on every record
    type -- verified on all vanilla + DLC records (17 types + ARMO/ARMA).
  * OMOD DATA / LNAM / MODS / MNAM / FNAM -- see fix_omod_data: layout
                     verified by exact-length parse of all 3,990 vanilla and
                     DLC OMOD records, with every remapped field resolving
                     to a record of the expected type

Curated single-FormID subrecords (record_type, code) -> we are confident
these are *always* a bare formid on that record type:
  (REFR/ACHR/ACRE/PGRE/PMIS/PARW/PBEA/PFLA/PCON/PBAR/PHZD, NAME) -- base object
  (DOOR, XTEL: offset 0)                                        -- teleport target
  (*, XEZN)   -- encounter zone
  (*, XLKR)   -- linked reference
  (*, XOWN)   -- owner (faction or npc)
  (CELL, XLCN/XCCM/XCIM/XCAS/XCMO/LTMP/XCWT) -- location, climate, image
              space, acoustic space, music, lighting template, water
  (CELL, XCLR/XPRI) -- region list / physics (precombined) reference list,
              a bare array of formids
  (CELL, XCRI) -- combined references: u32 mesh count, u32 slot count
              (slots = 2 x pairs), the mesh hashes, then (reference formid,
              mesh index) pairs; only the reference formids are remapped.
              Verified on every vanilla and DLC cell. A blob whose size
              doesn't equal 8 + 4 * meshes + 4 * slots returns None so it
              goes through the validated pass instead.

Navmesh data (layouts per xEdit 4.1.5's wbDefinitionsFO4; anything that
doesn't parse to the expected end returns False and is left alone):
  (NAVM, NVNM) -- pathing cell, edge-link navmeshes (11-byte links, then
              10-byte as a fallback) and door references, see _nvnm_layout
  (NAVM, MNAM) -- pre-cut map: reference FormID plus u16 triangle list
  (NAVI, NVMI) -- navmesh, merge arrays, door refs, pathing cell
  (NAVI, NVPP) -- preferred pathing navmesh sets and (navmesh, node) pairs

Learned schema (fo4_formid_schema.json, bundled into the exe by
BUILD_EXE.bat): for subrecords fix_record() returns None on,
schema_offsets_split gives the listed offsets and the offsets extrapolated
from the learned stride separately. The stride is wrong for some types
(EXPL DATA's floats), so merge.py trusts only the listed offsets even when
the owning plugin can't be loaded, and remaps an extrapolated offset only
when its value resolves to a record that really exists. Both JSON loaders
return {} silently when the file is missing; test_data_tables_present.py
guards against shipping without them.
"""
from __future__ import annotations

import struct
from typing import Callable, Optional

RemapFn = Callable[[int], int]

_PLACED_TYPES = {b"REFR", b"ACHR", b"ACRE", b"PGRE", b"PMIS", b"PARW", b"PBEA",
                  b"PFLA", b"PCON", b"PBAR", b"PHZD"}

_SIMPLE_SINGLE_FORMID = {b"XEZN", b"XLKR", b"XOWN"}

_CELL_SINGLE_FORMID = {b"XLCN", b"XCCM", b"XCIM", b"XCAS", b"XCMO", b"LTMP", b"XCWT"}

STRUCT_FIELD_LAYOUTS = {
    (b"NPC_", b"ACBS"): [
        ("flags", 0, 4),
        ("xp_value_offset", 4, 2),
        ("level_offset", 6, 2),
        ("calc_min_level", 8, 2),
        ("calc_max_level", 10, 2),
        ("disposition_base", 12, 2),
        ("template_flags", 14, 2),
        ("bleedout_override", 16, 2),
        ("unknown1", 18, 2),
    ],
}


def _remap_u32_at(data: bytes, offset: int, remap: RemapFn) -> bytes:
    (val,) = struct.unpack_from("<I", data, offset)
    if val == 0:
        return data
    new_val = remap(val)
    if new_val == val:
        return data
    out = bytearray(data)
    struct.pack_into("<I", out, offset, new_val)
    return bytes(out)


def fix_kwda(data: bytes, remap: RemapFn) -> bytes:
    if len(data) % 4 != 0:
        return data
    out = bytearray(data)
    n = len(data) // 4
    changed = False
    for i in range(n):
        (val,) = struct.unpack_from("<I", data, i * 4)
        if val == 0:
            continue
        new_val = remap(val)
        if new_val != val:
            struct.pack_into("<I", out, i * 4, new_val)
            changed = True
    return bytes(out) if changed else data


def fix_lvlo(data: bytes, remap: RemapFn) -> bytes:
    if len(data) < 8:
        return data
    return _remap_u32_at(data, 4, remap)


def fix_cnto(data: bytes, remap: RemapFn) -> bytes:
    if len(data) != 8:
        return data
    return _remap_u32_at(data, 0, remap)


_CTDA_FUNCS = None

_CTDA_FORMID_PARAM_TYPES = frozenset(('ptactor', 'ptactorbase', 'ptactorvalue', 'ptassociationtype',
    'ptbaseeffect', 'ptbaseobject', 'ptcell', 'ptclass', 'ptdamagetype', 'pteffectitem', 'ptencounterzone',
    'ptequiptype', 'pteventdata', 'ptfaction', 'ptfactionnull', 'ptformlist', 'ptfurniture', 'ptglobal',
    'ptidleform', 'ptkeyword', 'ptlocation', 'ptlocationreftype', 'ptowner', 'ptpackage', 'ptperk',
    'ptquest', 'ptrace', 'ptreference', 'ptregion', 'ptscene', 'ptvoicetype', 'ptweather', 'ptworldspace'))

def _ctda_funcs():
    global _CTDA_FUNCS
    if _CTDA_FUNCS is None:
        import json
        import os
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fo4_ctda_functions.json")
        try:
            with open(path, "r", encoding="utf-8") as fh:
                _CTDA_FUNCS = {int(k): v for k, v in json.load(fh).items()}
        except OSError:
            _CTDA_FUNCS = {}
    return _CTDA_FUNCS

def ctda_formid_offsets(data: bytes):
    if len(data) < 28:
        return []
    offsets = [4] if data[0] & 0x04 else []
    func = struct.unpack_from('<H', data, 8)[0]
    run_on = struct.unpack_from('<I', data, 20)[0]
    params = _ctda_funcs().get(func)
    if params:
        for index, kind in enumerate(params[:2]):
            if kind not in _CTDA_FORMID_PARAM_TYPES:
                continue
            if kind in ('ptreference', 'ptactor', 'ptpackage'):
                if data[0] & 0x02:
                    if not (index == 0 and func == 161 and run_on == 5):
                        continue
                elif data[0] & 0x08:
                    continue
            offsets.append(12 + index * 4)
    if run_on == 2:
        offsets.append(24)
    return offsets

def fix_ctda(data: bytes, remap: RemapFn) -> bytes:
    out = None
    for o in ctda_formid_offsets(data):
        (v,) = struct.unpack_from("<I", data, o)
        if v == 0:
            continue
        nv = remap(v)
        if nv != v:
            if out is None:
                out = bytearray(data)
            struct.pack_into("<I", out, o, nv)
    return bytes(out) if out is not None else data


class _VmadUnparseable(Exception):
    """Raised internally when a property's value type isn't one
    _parse_and_fix_property understands (Variable/ArrayOfVariable -- see
    _vmad_value_size). Carries the offset where the unparseable VALUE
    starts (immediately after that property's name+type+status bytes,
    which -- like everything before it -- have already been safely copied/
    remapped into the caller's `out` buffer). Only fix_vmad_scripts (the
    outermost call) catches this; at any nesting depth, `out` already holds
    a fully valid transformed prefix up to that offset, so the caller can
    always safely finish with `bytes(out) + data[off:]` regardless of how
    deep the recursion (a top-level property, or a member nested inside a
    Struct or Array-of-Struct property) was when it happened."""

    def __init__(self, off: int):
        self.off = off


def _fix_vmad_object(data: bytes, off: int, obj_format: int, remap: RemapFn) -> bytes:
    """One 8-byte VMAD object value. Object format 2 (every FO4 plugin):
    u16 unused, s16 alias, u32 FormID. Object format 1: u32 FormID, s16
    alias, u16 unused. Checked against xEdit's wbDefinitionsFO4 and the
    CC/vanilla data (a format 2 value's alias is -1 and its FormID sits at
    +4)."""
    fid_off = off + 4 if obj_format == 2 else off
    (form,) = struct.unpack_from("<I", data, fid_off)
    new_form = remap(form) if form else form
    chunk = bytearray(data[off:off + 8])
    struct.pack_into("<I", chunk, fid_off - off, new_form)
    return bytes(chunk)


def _parse_and_fix_property(data: bytes, off: int, obj_format: int, remap: RemapFn, out: bytearray) -> int:
    """Parses ONE full property entry (name length+bytes, type byte, status
    byte, value bytes) starting at `off`, appending its FormID-remapped
    bytes to `out`, and returns the offset just past it. Raises
    _VmadUnparseable if the value type isn't one we understand.

    Used both for a script's own top-level property list AND recursively
    for the member list of a Struct (type 7) or each struct entry of an
    Array-of-Struct (type 17) property -- Mutagen's actual (MIT-licensed)
    Fallout4 binary-translation code (AVirtualMachineAdapter.cs's
    FillProperties/GetScriptEntryStruct) confirms a struct's members use
    this EXACT SAME name+type+status+value shape as the top-level list,
    with no extra header: a Struct's value is just a uint32 member count
    followed by that many of these recursively-parsed entries, and an
    Array-of-Struct's value is a uint32 struct count followed by that many
    [uint32 member count + entries] groups. We were not able to find a
    second, independently-verified source for this specific nested-struct
    layout (VMAD Struct/Array-of-Struct is genuinely under-documented --
    even xEdit/FO4Edit's own maintainers have open, acknowledged issues
    about incompletely parsing it, e.g. TES5Edit/TES5Edit#826 and #544),
    but this is Mutagen's actual shipped, executable parsing/writing logic
    -- not a description that could be second-hand wrong -- and real FO4
    mods with Struct-typed properties (OMODs commonly use them) already
    depend on it round-tripping correctly. Mutagen's own code explicitly
    does NOT implement Variable (type 6) or Array-of-Variable (type 16) --
    those throw NotImplementedException in Mutagen itself -- so we don't
    attempt them either; they still safely bail via _vmad_value_size
    returning None, exactly as before this change.
    """
    (pname_len,) = struct.unpack_from("<H", data, off)
    out += data[off:off + 2 + pname_len]
    off += 2 + pname_len
    prop_type = data[off]
    prop_status = data[off + 1]
    out.append(prop_type)
    out.append(prop_status)
    off += 2
    if prop_type == 1:
        out += _fix_vmad_object(data, off, obj_format, remap)
        off += 8
    elif prop_type == 11:
        (count,) = struct.unpack_from("<I", data, off)
        out += data[off:off + 4]
        off += 4
        for _ in range(count):
            out += _fix_vmad_object(data, off, obj_format, remap)
            off += 8
    elif prop_type == 7:
        (member_count,) = struct.unpack_from("<I", data, off)
        out += data[off:off + 4]
        off += 4
        for _ in range(member_count):
            off = _parse_and_fix_property(data, off, obj_format, remap, out)
    elif prop_type == 17:
        (struct_count,) = struct.unpack_from("<I", data, off)
        out += data[off:off + 4]
        off += 4
        for _ in range(struct_count):
            (member_count,) = struct.unpack_from("<I", data, off)
            out += data[off:off + 4]
            off += 4
            for _ in range(member_count):
                off = _parse_and_fix_property(data, off, obj_format, remap, out)
    else:
        size = _vmad_value_size(prop_type, data, off)
        if size is None:
            raise _VmadUnparseable(off)
        out += data[off:off + size]
        off += size
    return off


def fix_vmad_scripts(data: bytes, remap: RemapFn) -> tuple:
    """Parse & fix the main VMAD script/property list. Returns
    (new_bytes, trailing_start_offset) where trailing_start_offset is how
    many bytes of `data` we understood -- callers should treat
    data[trailing_start_offset:] (fragments) as opaque and flag it if it
    might contain stale references."""
    try:
        out = bytearray()
        off = 0
        version, obj_format = struct.unpack_from("<hh", data, off)
        out += data[0:4]
        off = 4
        (script_count,) = struct.unpack_from("<h", data, off)
        out += data[off:off + 2]
        off += 2
        for _ in range(script_count):
            (name_len,) = struct.unpack_from("<H", data, off)
            name = data[off + 2:off + 2 + name_len]
            out += data[off:off + 2 + name_len]
            off += 2 + name_len
            status = data[off]
            out.append(status)
            off += 1
            (prop_count,) = struct.unpack_from("<H", data, off)
            out += data[off:off + 2]
            off += 2
            for _ in range(prop_count):
                try:
                    off = _parse_and_fix_property(data, off, obj_format, remap, out)
                except _VmadUnparseable as e:
                    return bytes(out) + data[e.off:], e.off
        return bytes(out) + data[off:], off
    except (struct.error, IndexError):
        return data, len(data)


def _vmad_value_size(prop_type: int, data: bytes, off: int) -> Optional[int]:
    """Byte length of a VMAD script property's value, keyed by the real
    property-type enum: 0=None 1=Object 2=String 3=Int 4=Float 5=Bool
    6=Variable 7=Struct 11=ArrayOfObject 12=ArrayOfString 13=ArrayOfInt
    14=ArrayOfFloat 15=ArrayOfBool 16=ArrayOfVariable 17=ArrayOfStruct.
    (Confirmed against the Mutagen library's Fallout4/ScriptProperty.cs
    enum and binary read/write code, which matches the documented Skyrim
    VMAD layout for the types the two games share.) Object, ArrayOfObject,
    Struct, and ArrayOfStruct are all handled directly by the caller
    (_parse_and_fix_property) since they carry FormIDs (directly, or
    nested inside member properties) -- everything else lands here.
    """
    if prop_type == 0:
        return 0
    if prop_type == 3:
        return 4
    if prop_type == 4:
        return 4
    if prop_type == 5:
        return 1
    if prop_type == 2:
        (slen,) = struct.unpack_from("<H", data, off)
        return 2 + slen
    if prop_type in (13, 14, 15):
        (count,) = struct.unpack_from("<I", data, off)
        elem = {13: 4, 14: 4, 15: 1}[prop_type]
        return 4 + count * elem
    if prop_type == 12:
        (count,) = struct.unpack_from("<I", data, off)
        pos = off + 4
        for _ in range(count):
            (slen,) = struct.unpack_from("<H", data, pos)
            pos += 2 + slen
        return pos - off
    return None


_MATERIAL_SWAP_CODES = (b"MODS", b"MO2S", b"MO3S", b"MO4S", b"MO5S")
_OMOD_PROP_SIZE = 24
_OMOD_INCLUDE_SIZE = 7
_OMOD_FORMID_VALUE_TYPES = (4, 6)
_OMOD_KNOWN_VALUE_TYPES = (0, 1, 2, 4, 5, 6)


def fix_omod_data(data: bytes, remap: RemapFn):
    """Return (new_data, understood); understood is True or None. Layout of OMOD DATA, verified by
    parsing every one of the 3,990 OMOD records in Fallout4.esm plus all six
    official DLC masters: each record's DATA is consumed to exactly its last
    byte, and every field below that this function remaps resolved to a
    record of the expected type in all of them (Attach Point and every
    Attach Parent Slot to KYWD; every Include to OMOD; every FormID-typed
    property Value 1 to KYWD/ENCH/WEAP/MSWP/ZOOM/PROJ/DMGT/AVIF):

      u32 include_count, u32 property_count, 2 bytes (unused/unknown),
      4-byte form type, u8 max rank, u8 level-tier offset,
      u32 attach_point (KYWD), u32 slot_count + slot_count * u32 (KYWD),
      u32 item_count + item_count * 8 bytes (never non-zero in vanilla, so
      the item layout is NOT verified -- a non-zero count is left alone and
      handed back as None so the post-merge stale-reference scan still covers it),
      include_count * 7 bytes (u32 OMOD formid, u8, u8, u8),
      property_count * 24 bytes (u32 value_type, u32 function_type,
      u16 property + 2 pad, u32 value1, u32 value2, u32 unused) -- value1 is
      a FormID only when value_type is 4 (FormID,Int) or 6 (FormID,Float);
      for every other value type value1 is a plain int/float/bool/enum and
      must not be touched.

    Any shape that doesn't fit exactly, or any property value type outside
    the verified set, is returned byte-for-byte unchanged with understood=None, which
    routes the subrecord to merge.py's stale-reference scan.
    """
    n = len(data)
    if n < 28:
        return data, None
    include_count, property_count = struct.unpack_from("<II", data, 0)
    slot_count_off = 20
    slot_count = struct.unpack_from("<I", data, slot_count_off)[0]
    items_count_off = slot_count_off + 4 + 4 * slot_count
    if items_count_off + 4 > n:
        return data, None
    if struct.unpack_from("<I", data, items_count_off)[0] != 0:
        return data, None
    includes_off = items_count_off + 4
    props_off = includes_off + _OMOD_INCLUDE_SIZE * include_count
    if props_off + _OMOD_PROP_SIZE * property_count != n:
        return data, None
    for i in range(property_count):
        if struct.unpack_from("<I", data, props_off + _OMOD_PROP_SIZE * i)[0] not in _OMOD_KNOWN_VALUE_TYPES:
            return data, None
    out = data
    out = _remap_u32_at(out, 16, remap)
    for i in range(slot_count):
        out = _remap_u32_at(out, slot_count_off + 4 + 4 * i, remap)
    for i in range(include_count):
        out = _remap_u32_at(out, includes_off + _OMOD_INCLUDE_SIZE * i, remap)
    for i in range(property_count):
        base = props_off + _OMOD_PROP_SIZE * i
        if struct.unpack_from("<I", data, base)[0] in _OMOD_FORMID_VALUE_TYPES:
            out = _remap_u32_at(out, base + 12, remap)
    return out, True


def fix_obts(data: bytes, remap: RemapFn):
    """Object template combination (OBTS) on WEAP/ARMO/NPC_ and other templated
    records. Layout checked against every OBTS in Fallout4.esm, the CC files and
    the CCCCC sources (2,815 subrecords, all consumed exactly): u32 include
    count, u32 property count, u8 level min, u8 unused, u8 level max, u8 unused,
    s16 parent combination index, u8 default, u8 keyword count, keyword count *
    u32 KYWD, u8 min level for ranks, u8 alt levels per tier, include count * 7
    bytes (u32 OMOD, u8 attach point index, u8 optional, u8 don't use all),
    property count * 24 bytes laid out as in OMOD DATA (value 1 is a FormID
    only for value types 4 and 6). Anything else is returned untouched."""
    n = len(data)
    if n < 18:
        return data, None
    include_count, property_count = struct.unpack_from("<II", data, 0)
    kw = data[15]
    includes_off = 18 + 4 * kw
    props_off = includes_off + 7 * include_count
    if props_off + 24 * property_count != n:
        return data, None
    out = data
    for i in range(kw):
        out = _remap_u32_at(out, 16 + 4 * i, remap)
    for i in range(include_count):
        out = _remap_u32_at(out, includes_off + 7 * i, remap)
    for i in range(property_count):
        base = props_off + 24 * i
        if data[base] in (4, 6):
            out = _remap_u32_at(out, base + 12, remap)
    return out, True


def _fix_object(data: bytes, off: int, obj_format: int, remap: RemapFn, out: bytearray) -> int:
    out += _fix_vmad_object(data, off, obj_format, remap)
    return off + 8


def _fix_script_entry(data: bytes, off: int, obj_format: int, remap: RemapFn, out: bytearray) -> int:
    (name_len,) = struct.unpack_from("<H", data, off)
    out += data[off:off + 3 + name_len]
    off += 3 + name_len
    (prop_count,) = struct.unpack_from("<H", data, off)
    out += data[off:off + 2]
    off += 2
    for _ in range(prop_count):
        off = _parse_and_fix_property(data, off, obj_format, remap, out)
    return off


_FRAGMENT_HEAD_BYTES = {b"TERM": 1, b"PERK": 1, b"INFO": 2, b"PACK": 2, b"SCEN": 2}


def fix_fragment_script_trailer(data: bytes, off: int, head: int, remap: RemapFn):
    """Fragment trailer on TERM/PERK (u8 version) and INFO/PACK/SCEN (u8
    version, u8 flags), per xEdit 4.1.5: the header bytes are followed by
    one script entry (name, status, properties) that holds the fragment
    script's own properties, then the fragment list, which carries no
    FormIDs and is copied as-is. Only the script entry is remapped; returns
    None if it doesn't parse cleanly."""
    try:
        (obj_format,) = struct.unpack_from("<h", data, 2)
        o = off + head
        (name_len,) = struct.unpack_from("<H", data, o)
        name = data[o + 2:o + 2 + name_len]
        if not name or not all(32 <= c < 127 for c in name):
            return None
        out = bytearray(data[off:o])
        o = _fix_script_entry(data, o, obj_format, remap, out)
        if o > len(data):
            return None
        return bytes(out) + data[o:]
    except (struct.error, IndexError, _VmadUnparseable):
        return None


def fix_qust_vmad_trailer(data: bytes, off: int, remap: RemapFn):
    """The quest-specific VMAD trailer, per xEdit 4.1.5's
    wbVMADFragmentedQUST: fragment block (bind-data version, fragment
    count, fragment script name, its flags and properties when the name
    isn't empty, then the fragments themselves), followed by the
    u16-counted alias list (alias object, VMAD version, object format,
    u16-counted alias scripts). The alias object holds the quest's own
    FormID, so a renumbered quest needs it remapped or every alias script
    on that quest stops attaching. Returns the fixed trailer or None if
    it doesn't parse to the exact end."""
    try:
        (obj_format,) = struct.unpack_from("<h", data, 2)
        out = bytearray()
        o = off
        out += data[o:o + 1]
        o += 1
        (frag_count,) = struct.unpack_from("<H", data, o)
        out += data[o:o + 2]
        o += 2
        (name_len,) = struct.unpack_from("<H", data, o)
        out += data[o:o + 2 + name_len]
        o += 2 + name_len
        if name_len:
            out += data[o:o + 1]
            o += 1
            (prop_count,) = struct.unpack_from("<H", data, o)
            out += data[o:o + 2]
            o += 2
            for _ in range(prop_count):
                o = _parse_and_fix_property(data, o, obj_format, remap, out)
        for _ in range(frag_count):
            start = o
            o += 9
            for _ in range(2):
                (ln,) = struct.unpack_from("<H", data, o)
                o += 2 + ln
            out += data[start:o]
        (alias_count,) = struct.unpack_from("<H", data, o)
        out += data[o:o + 2]
        o += 2
        for _ in range(alias_count):
            o = _fix_object(data, o, obj_format, remap, out)
            (_v, a_fmt) = struct.unpack_from("<hh", data, o)
            out += data[o:o + 4]
            o += 4
            (script_count,) = struct.unpack_from("<H", data, o)
            out += data[o:o + 2]
            o += 2
            for _ in range(script_count):
                o = _fix_script_entry(data, o, a_fmt, remap, out)
        if o != len(data):
            return None
        return bytes(out)
    except (struct.error, IndexError, _VmadUnparseable):
        return None


_SCHEMA = None


def _load_schema():
    global _SCHEMA
    if _SCHEMA is None:
        import json
        import os
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fo4_formid_schema.json")
        try:
            with open(path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
        except OSError:
            raw = {}
        _SCHEMA = {}
        for key, v in raw.items():
            rt, code = key.split("|")
            st = v["stride"]
            _SCHEMA[(rt.encode("latin1"), code.encode("latin1"))] = (tuple(v["offs"]), (st[0], tuple(st[1]) if isinstance(st[1], list) else st[1]) if st else None)
    return _SCHEMA


def schema_offsets_split(rtype: bytes, code: bytes, length: int):
    """FormID positions inside a subrecord, learned empirically from every
    record of Fallout4.esm, all six DLC masters and the free Creations
    (see scripts/learnschema.py in the Necessity build notes): a byte
    offset is listed only when at least 98% of the non-zero values ever
    seen there resolve to a record that really exists in the file's own
    master chain. Used only for subrecords fix_record() doesn't parse
    itself, so master-index and own-record renumbering reaches fields
    such as ARMO RNAM, WEAP DNAM ammo, COBJ components and CELL XPRI.

    Returns (listed offsets, offsets extrapolated from the learned stride). The
    stride is a generalization that doesn't hold for every field (EXPL
    DATA's floats after its six FormIDs, for example), so merge.py trusts
    the listed offsets and remaps an extrapolated offset only when its
    value really resolves."""
    entry = _load_schema().get((rtype, code))
    if entry is None:
        return [], []
    offs, stride = entry
    out = [o for o in offs if o + 4 <= length]
    extra = []
    if stride is not None:
        step, residues = stride
        if isinstance(residues, int):
            residues = (residues,)
        residues = set(residues)
        o = offs[-1] + 4
        while o + 4 <= length:
            if o % step in residues:
                extra.append(o)
            o += 4
    return out, extra


def _fix_by_layout(data: bytes, offs, remap: RemapFn):
    if offs is None:
        return data, False
    out = bytearray(data)
    for o in offs:
        struct.pack_into("<I", out, o, remap(struct.unpack_from("<I", data, o)[0]))
    return bytes(out), True


def _u32_array(data: bytes, o: int, offs: list, stride: int = 4, at: int = 0) -> int:
    (cnt,) = struct.unpack_from("<I", data, o)
    o += 4
    for i in range(cnt):
        offs.append(o + i * stride + at)
    return o + cnt * stride


def fix_xcri(data: bytes, remap: RemapFn):
    """CELL XCRI (combined reference index): mesh count, then a count of
    u32 slots that hold (reference FormID, combined mesh index) pairs,
    the mesh-hash array, then those pairs. Checked against every cell in
    Fallout4.esm and the DLC masters: the slot count is twice the pair
    count, so the blob is 8 + 4 * meshes + 4 * slots bytes long."""
    if len(data) < 8:
        return data, False
    meshes, slots = struct.unpack_from("<II", data, 0)
    start = 8 + meshes * 4
    if slots % 2 or start + slots * 4 != len(data):
        return data, False
    out = bytearray(data)
    for i in range(slots // 2):
        o = start + i * 8
        struct.pack_into("<I", out, o, remap(struct.unpack_from("<I", data, o)[0]))
    return bytes(out), True


def _nvnm_layout(data: bytes, edge_size: int):
    """Byte offsets of every FormID in an NVNM (navmesh geometry) blob, or
    None if it doesn't parse cleanly with this edge-link size. Layout per
    xEdit 4.1.5's wbDefinitionsFO4.pas (wbNVNM): version, pathing cell
    (CRC, worldspace, then grid coords or the cell when the worldspace is
    null), then u32-counted arrays of 12-byte vertices, 21-byte triangles,
    edge links (type 0-3, navmesh, triangle, plus a 1-byte edge index on
    form version > 127) and door triangles (triangle, door type, and the
    door reference only when the type is non-zero). Everything after the
    door triangles holds no FormIDs, so parsing stops there; every edge
    type and door type is checked against its known values instead."""
    n = len(data)
    try:
        offs = []
        o = 8
        (wrld,) = struct.unpack_from("<I", data, o)
        offs.append(o)
        o += 4
        if wrld == 0:
            offs.append(o)
        o += 4
        (cnt,) = struct.unpack_from("<I", data, o); o += 4 + cnt * 12
        (cnt,) = struct.unpack_from("<I", data, o); o += 4 + cnt * 21
        (cnt,) = struct.unpack_from("<I", data, o); o += 4
        for _ in range(cnt):
            (etype,) = struct.unpack_from("<I", data, o)
            if etype > 3:
                return None
            offs.append(o + 4)
            o += edge_size
        (cnt,) = struct.unpack_from("<I", data, o); o += 4
        for _ in range(cnt):
            (dtype,) = struct.unpack_from("<I", data, o + 2)
            o += 6
            if dtype != 0:
                if dtype != 0xE48B73F3:
                    return None
                offs.append(o)
                o += 4
        if o + 4 > n or any(x + 4 > n for x in offs):
            return None
        return offs
    except struct.error:
        return None


def fix_nvnm(data: bytes, remap: RemapFn):
    if len(data) < 16:
        return data, False
    offs = _nvnm_layout(data, 11)
    if offs is None:
        offs = _nvnm_layout(data, 10)
    if offs is None:
        return data, False
    out = bytearray(data)
    for o in offs:
        struct.pack_into("<I", out, o, remap(struct.unpack_from("<I", data, o)[0]))
    return bytes(out), True


def _nvmi_layout(data: bytes):
    """NAVI NVMI (navigation map info), per xEdit 4.1.5's wbDefinitionsFO4:
    navmesh, 20 bytes of position data, u32-counted Merged To and
    Preferred Merges navmesh arrays, u32-counted (door type, door ref)
    pairs, an island flag with optional island data (24 bytes, 6-byte
    triangles, 12-byte vertices), then the pathing cell (CRC, worldspace,
    grid coords or the cell when the worldspace is null)."""
    try:
        offs = [0]
        o = 24
        o = _u32_array(data, o, offs)
        o = _u32_array(data, o, offs)
        o = _u32_array(data, o, offs, 8, 4)
        island = data[o]
        o += 1
        if island:
            o += 24
            (cnt,) = struct.unpack_from("<I", data, o); o += 4 + cnt * 6
            (cnt,) = struct.unpack_from("<I", data, o); o += 4 + cnt * 12
        o += 4
        (wrld,) = struct.unpack_from("<I", data, o)
        offs.append(o)
        o += 4
        if wrld == 0:
            offs.append(o)
        o += 4
        if o != len(data):
            return None
        return offs
    except (struct.error, IndexError):
        return None


def _nvpp_layout(data: bytes):
    """NAVI NVPP (preferred pathing): u32-counted sets of u32-counted
    navmesh arrays, then u32-counted (navmesh, node index) pairs."""
    try:
        offs = []
        (sets,) = struct.unpack_from("<I", data, 0)
        o = 4
        for _ in range(sets):
            o = _u32_array(data, o, offs)
        o = _u32_array(data, o, offs, 8, 0)
        if o != len(data):
            return None
        return offs
    except struct.error:
        return None


def fix_navm_mnam(data: bytes, remap: RemapFn):
    """NAVM MNAM (pre-cut map): entries of reference FormID followed by a
    u16-counted array of u16 triangle indices."""
    out = bytearray(data)
    o = 0
    n = len(data)
    while o < n:
        if o + 6 > n:
            return data, False
        struct.pack_into("<I", out, o, remap(struct.unpack_from("<I", data, o)[0]))
        (cnt,) = struct.unpack_from("<H", data, o + 4)
        o += 6 + cnt * 2
    if o != n:
        return data, False
    return bytes(out), True


def fix_record(rtype: bytes, code: bytes, data: bytes, remap: RemapFn):
    """Return (new_data, fully_understood: bool)."""
    if code == b"KWDA":
        return fix_kwda(data, remap), True
    if code == b"OBTS":
        return fix_obts(data, remap)
    if code == b"XLKR" and len(data) == 8:
        return _remap_u32_at(_remap_u32_at(data, 0, remap), 4, remap), True
    if code == b"LVLO":
        return fix_lvlo(data, remap), True
    if code == b"CNTO":
        return fix_cnto(data, remap), True
    if code == b"CTDA":
        return fix_ctda(data, remap), True
    if code == b"LNAM" and rtype == b"FLST":
        if len(data) == 4:
            return _remap_u32_at(data, 0, remap), True
        return data, False
    if code == b"VMAD":
        new_data, understood_len = fix_vmad_scripts(data, remap)
        if understood_len < len(data) and rtype == b"QUST":
            trailer = fix_qust_vmad_trailer(data, understood_len, remap)
            if trailer is not None:
                return new_data[:understood_len] + trailer, True
        if understood_len < len(data) and rtype in _FRAGMENT_HEAD_BYTES:
            trailer = fix_fragment_script_trailer(data, understood_len, _FRAGMENT_HEAD_BYTES[rtype], remap)
            if trailer is not None:
                return new_data[:understood_len] + trailer, False
        return new_data, understood_len >= len(data)
    if code in _MATERIAL_SWAP_CODES and len(data) == 4:
        return _remap_u32_at(data, 0, remap), True
    if rtype == b"OMOD":
        if code == b"DATA":
            return fix_omod_data(data, remap)
        if code in (b"LNAM", b"MODS") and len(data) == 4:
            return _remap_u32_at(data, 0, remap), True
        if code in (b"MNAM", b"FNAM") and len(data) % 4 == 0:
            return fix_kwda(data, remap), True
    if code == b"NAME" and rtype in _PLACED_TYPES and len(data) == 4:
        return _remap_u32_at(data, 0, remap), True
    if code in _SIMPLE_SINGLE_FORMID and len(data) == 4:
        return _remap_u32_at(data, 0, remap), True
    if rtype == b"CELL":
        if code in _CELL_SINGLE_FORMID and len(data) == 4:
            return _remap_u32_at(data, 0, remap), True
        if code in (b"XCLR", b"XPRI") and len(data) % 4 == 0:
            out = data
            for off in range(0, len(data), 4):
                out = _remap_u32_at(out, off, remap)
            return out, True
        if code == b"XCRI":
            new_data, ok = fix_xcri(data, remap)
            return new_data, (True if ok else None)
    if code == b"NVNM" and rtype == b"NAVM":
        return fix_nvnm(data, remap)
    if code == b"NVMI" and rtype == b"NAVI":
        return _fix_by_layout(data, _nvmi_layout(data), remap)
    if code == b"NVPP" and rtype == b"NAVI":
        return _fix_by_layout(data, _nvpp_layout(data), remap)
    if code == b"MNAM" and rtype == b"NAVM":
        return fix_navm_mnam(data, remap)
    if code == b"XTEL" and rtype == b"DOOR" and len(data) >= 4:
        return _remap_u32_at(data, 0, remap), True
    return data, None
