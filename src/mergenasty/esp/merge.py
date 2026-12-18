"""
The merge engine.

Scope and safety notes (read this before touching the logic below):

  * Every record that isn't a leveled list / formlist / keyword-bearing type
    is resolved by straightforward "last selected plugin wins" override
    resolution -- the same rule zMerge/zEdit use. Where the winner and a
    loser are byte-identical, that's not reported as a conflict (it's not
    one). Where they differ, it's reported so nothing is silently thrown
    away without the user knowing. If the caller supplied a MasterLookup
    (main.run_merge's optional master_search_folders), that default is
    upgraded to a 3-way, subrecord-level delta merge against the record's
    original master definition instead -- see _delta_merge_record -- so
    two sources changing *different* fields of the same record both
    survive. That upgrade only ever applies to single-occurrence
    subrecords with a locatable baseline; anything repeating, VMAD/KWDA,
    or without a baseline still falls back to plain last-wins. For a
    short, independently-verified list of (record_type, subrecord_code)
    pairs (currently just NPC_'s ACBS -- see fieldmap.STRUCT_FIELD_LAYOUTS),
    the delta merge reaches one level deeper and diffs INSIDE the struct
    field by field, so two sources packing different edits into the same
    subrecord (one retunes disposition, another changes a level range)
    both survive too -- see _resolve_struct_fields.

  * LVLI, LVLN (leveled lists) and FLST (formlists) are deep-merged: entries
    from every contributing plugin are UNIONed rather than the whole record
    being replaced by whichever plugin loaded last. This is the single
    biggest, best-documented category of things zMerge gets wrong (two mods
    each adding a weapon to the same leveled list -- zMerge keeps only one).
    LVLI/LVLN entries are unioned by taking each distinct entry's MAXIMUM
    count across contributors rather than summing every contributor's full
    list -- see _deep_merge_lvl's docstring for why the naive sum silently
    inflated the drop chance of every entry a list already had, in exactly
    the multi-mod-override case this method exists to handle. This project
    doesn't implement Wrye Bash's opt-in Delev tag (respecting a mod's
    *deliberate removal* of an inherited entry) -- see the "Smash Patch"
    section of the README for why that specifically needs an explicit
    per-mod signal to do safely, which this tool doesn't collect.

  * Any record carrying a KWDA (keyword array) has its keyword list unioned
    across conflicting versions of that record, on top of whichever
    override wins for everything else in the record.

  * CELL and WRLD content is merged cell-by-cell and worldspace-by-
    worldspace (see _merge_interior_cells/_merge_worldspaces and the
    module-level tree-shape helpers above them) -- two selected plugins
    touching entirely different cells, or adding different exterior cells
    to the same worldspace, both survive intact, instead of one plugin's
    whole top-level CELL or WRLD group winning just because more than one
    plugin happened to contribute to that same label. The one thing this
    deliberately still does NOT attempt: reliably splicing two different
    plugins' edits to the exact SAME cell's placed-object tree, which needs
    the kind of full per-record schema xEdit has and we don't have a safe
    way to reconstruct here. When more than one selected plugin genuinely
    touches the same individual cell (or the same worldspace record
    itself), that one cell's/worldspace's own fields go through the same
    conflict/delta-merge machinery any other record gets, its placed-object
    content comes from whichever plugin was listed last, and both are
    clearly flagged -- scoped to that one cell, not the whole tree -- so
    the user knows to check it (or handle that one conflict in xEdit first,
    per the usual workflow). If a plugin's CELL/WRLD tree doesn't match the
    documented block/sub-block shape these helpers confidently recognize,
    this falls back to the old whole-subtree last-wins behavior for that
    top-level group rather than guess at an unfamiliar layout.

  * FormIDs are renumbered by necessity: every plugin being merged had its
    own "new records start here" numbering, and those ranges collide once
    everything lands in one file. Every reference we can identify with
    confidence (VMAD scripts, CTDA's reference field, KWDA arrays, LVLO
    entries, FLST members, CNTO container/inventory entries, placed-object
    base objects, a short list of other well-known single-FormID fields) is
    fixed up to point at the new number. This includes a source's own
    record identity and any FormID-labeled Group (a worldspace's or cell's
    own "Children" groups) inside a CELL/WRLD structural subtree taken
    wholesale from one source (see _fix_record_tree) -- those need the same
    renumbering as everything else landing in the same merged file.
    Anywhere we're not certain a raw 4 bytes is even a FormID, we leave it
    untouched -- except for the one case we can still resolve with total
    confidence after the fact: an EXACT match against one of a source's own
    (finite, fully-known) old FormIDs, found anywhere in an otherwise-
    unparsed subrecord, gets corrected in place as a genuine fix rather
    than just flagged (see _scan_for_stale_refs) -- an exact match isn't a
    guess. A reference to an *external* master whose byte pattern we can't
    otherwise identify is NOT touched this way (too much false-positive
    risk from small, generic-looking index+id values) and is left for
    manual review if it turns up in the final report.
"""
from __future__ import annotations

import struct
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from . import fieldmap, xeditschema
from .binary import Group, Plugin, Record, Subrecord, FLAG_COMPRESSED, FLAG_DELETED
from .formid import MASK_LOW, MergedMasterTable, OwnRecordAllocator, ResolvedLocal, norm, resolve
from .masters import MasterLookup

_DELTA_EXCLUDED_CODES = {b"VMAD", b"KWDA", b"KSIZ"}

_SCAN_SKIP_CODES = {b"MHDT", b"VHGT", b"VNML", b"VCLR", b"VTXT", b"OBND", b"XCLL", b"XCLW", b"XCLC",
                    b"PCMB", b"VISI", b"RVIS", b"NAM0", b"NAM9", b"XSCL", b"XRDS",
                    b"MODT", b"MO2T", b"MO3T", b"MO4T", b"MO5T", b"DMDT"}

DEEP_MERGE_TYPES = {b"LVLI", b"LVLN", b"FLST", b"NAVI"}
STRUCTURAL_TYPES = {b"CELL", b"WRLD"}
_PRECOMBINE_CODES = (b"XCRI", b"XPRI", b"PCMB", b"VISI", b"RVIS")
_QUEST_CHILD_TYPES = {b"DIAL", b"SCEN", b"INFO"}
FO4_TOP_ORDER = ("GMST KYWD LCRT AACT TRNS CMPO TXST GLOB DMGT CLAS FACT HDPT RACE SOUN ASPC MGEF LTEX ENCH SPEL "
                 "ACTI TACT ARMO BOOK CONT DOOR INGR LIGH MISC STAT SCOL MSTT GRAS TREE FLOR FURN WEAP AMMO NPC_ "
                 "LVLN KEYM ALCH IDLM NOTE PROJ HAZD BNDS TERM LVLI WTHR CLMT SPGD RFCT REGN NAVI CELL WRLD QUST "
                 "IDLE PACK CSTY LSCR ANIO WATR EFSH EXPL DEBR IMGS IMAD FLST PERK BPTD ADDN AVIF CAMS CPTH VTYP "
                 "MATT IPCT IPDS ARMA ECZN LCTN MESG DOBJ DFOB LGTM MUSC FSTP FSTS SMBN SMQN SMEN MUST DLVW EQUP "
                 "RELA ASTP OTFT ARTO MATO MOVT SNDR SNCT SOPM COLL CLFM REVB PKIN RFGP AMDL LAYR COBJ OMOD MSWP "
                 "ZOOM INNR KSSM AECH SCCO AORU SCSN STAG NOCM LENS GDRY OVIS").split()


def _top_order_key(label: bytes):
    name = label.decode("latin1")
    return (FO4_TOP_ORDER.index(name) if name in FO4_TOP_ORDER else len(FO4_TOP_ORDER), name)


def _with_tifc(rec: Record, count: int) -> Record:
    if not any(s.code == b"TIFC" for s in rec.subrecords):
        return rec
    subs = [Subrecord(b"TIFC", struct.pack("<I", count)) if s.code == b"TIFC" else s for s in rec.subrecords]
    return Record(rec.type, rec.flags, rec.form_id, rec.revision, rec.version, rec.unknown, subs)

_FORMID_LABEL_GROUP_TYPES = {1, 6, 7, 8, 9, 10}


@dataclass
class MergeWarning:
    kind: str
    detail: str


@dataclass
class MergeReport:
    sources: List[str] = field(default_factory=list)
    total_input_records: int = 0
    output_record_count: int = 0
    new_records_renumbered: int = 0
    conflicts_overridden: List[str] = field(default_factory=list)
    deep_merges: List[str] = field(default_factory=list)
    structural_conflicts: List[str] = field(default_factory=list)
    cell_children_spliced: List[str] = field(default_factory=list)
    validated_external_remaps: Dict[str, int] = field(default_factory=dict)
    schema_fields_remapped: int = 0
    xedit_fields_remapped: int = 0
    cell_lists_combined: List[str] = field(default_factory=list)
    possible_stale_refs: List[str] = field(default_factory=list)
    vmad_fragments_unverified: List[str] = field(default_factory=list)
    identical_duplicates_dropped: int = 0
    max_own_local_id: int = 0
    cell_worldspace_labels: List[str] = field(default_factory=list)
    delta_merges: List[str] = field(default_factory=list)
    delta_merge_field_conflicts: List[str] = field(default_factory=list)
    delta_merge_no_baseline: List[str] = field(default_factory=list)
    leveled_list_entries_deduped: int = 0
    consumed_plugin_redirects_used: List[str] = field(default_factory=list)
    rename_map_status: Optional[str] = None
    base_formids_preserved: Optional[str] = None

    def summary_lines(self) -> List[str]:
        lines = [
            f"Merged {len(self.sources)} plugin(s): {', '.join(self.sources)}",
            f"Total input records considered: {self.total_input_records}",
            f"Records in merged output: {self.output_record_count}",
            f"New records renumbered: {self.new_records_renumbered}",
            f"Deep-merged leveled lists / formlists: {len(self.deep_merges)}",
            f"Override conflicts resolved (last-selected-plugin wins): {len(self.conflicts_overridden)}",
            f"Identical duplicate overrides silently collapsed: {self.identical_duplicates_dropped}",
        ]
        if self.leveled_list_entries_deduped:
            lines.append(
                f"Leveled-list entry repetitions avoided (would have inflated drop chances): "
                f"{self.leveled_list_entries_deduped}"
            )
        if self.delta_merges:
            lines.append(f"Smash-merged records (combined field-level changes from multiple sources): {len(self.delta_merges)}")
        if self.base_formids_preserved:
            lines.append(self.base_formids_preserved)
        if self.rename_map_status:
            lines.append(self.rename_map_status)
        if self.consumed_plugin_redirects_used:
            lines.append(
                f"References redirected away from a plugin consumed by another merge job: "
                f"{len(self.consumed_plugin_redirects_used)}"
            )
        if self.validated_external_remaps:
            lines.append(f"Master-index references fixed inside unparsed subrecords (validated against each master's own records): {sum(self.validated_external_remaps.values())}")
        if self.cell_children_spliced:
            lines.append(f"Cells whose placed objects from several plugins were spliced reference-by-reference: {len(self.cell_children_spliced)}")
        if self.cell_lists_combined:
            lines.append(f"Cell precombine/previs lists and grid flags combined from several plugins: {len(self.cell_lists_combined)}")
        if self.xedit_fields_remapped:
            lines.append(f"Subrecords with definite FormID fields parsed through xEdit's FO4 record layouts: {self.xedit_fields_remapped}")
        if self.schema_fields_remapped:
            lines.append(f"Subrecords whose FormIDs were remapped through the learned FO4 field schema: {self.schema_fields_remapped}")
        if self.structural_conflicts:
            lines.append(f"!! CELL/WRLD structural conflicts (manual review recommended): {len(self.structural_conflicts)}")
        if self.possible_stale_refs:
            lines.append(f"Items flagged for review (see below for self-references auto-corrected vs. genuine manual-review items): {len(self.possible_stale_refs)}")
        if self.vmad_fragments_unverified:
            lines.append(f"!! VMAD script fragments not verified (record-type-specific trailer): {len(self.vmad_fragments_unverified)}")
        return lines


def _insert_position(out: List[Subrecord], code: bytes, refs: List[Record]) -> int:
    """Where a subrecord code the winning record lacks belongs: right after
    the nearest code that precedes it in a record that has it (baseline
    first, then the contributing sources), else right before the nearest
    code that follows it there, else at the end. Appending blindly put
    fields like ARMO EITM after the object-template STOP marker, which the
    game and xEdit read as out of order."""
    out_codes = [s.code for s in out]
    for ref in refs:
        ref_codes = [s.code for s in ref.subrecords]
        if code not in ref_codes:
            continue
        i = ref_codes.index(code)
        for prev in reversed(ref_codes[:i]):
            if prev in out_codes:
                return len(out_codes) - out_codes[::-1].index(prev)
        for nxt in ref_codes[i + 1:]:
            if nxt in out_codes:
                return out_codes.index(nxt)
    return len(out)


def _cmp_norm(code: bytes, data: bytes) -> bytes:
    if code == b"CTDA" and len(data) >= 4:
        return data[:1] + data[4:]
    if code == b"XCLC" and len(data) == 12:
        return data[:9]
    return data


def _record_label(rec: Record) -> str:
    edid = rec.find(b"EDID")
    name = edid.rstrip(b"\x00").decode("cp1252", "replace") if edid else ""
    return f"{rec.type.decode()}:{name or hex(rec.form_id)}"


class _SourceContext:
    def __init__(self, filename: str, plugin: Plugin, merged_names: set):
        self.filename = filename
        self.norm = norm(filename)
        self.plugin = plugin
        self.merged_names = merged_names

    def resolve_formid(self, form_id: int):
        return resolve(form_id, self.plugin.masters, self.filename)


def _is_internal(origin_norm: str, merged_names: set) -> bool:
    return origin_norm in merged_names


def _lvlo_entries(data: bytes) -> List[bytes]:
    step = 12 if len(data) % 12 == 0 else None
    if step is None:
        return []
    return [data[i:i + step] for i in range(0, len(data), step)]


def _typed_children(group: Group, sub_type: int) -> Optional[List[Group]]:
    """group's children, if every single one is itself a Group of exactly
    `sub_type` -- otherwise None."""
    result: List[Group] = []
    for c in group.children:
        if not (isinstance(c, Group) and c.group_type == sub_type):
            return None
        result.append(c)
    return result


def _flat_cell_units(children) -> Optional[List[Tuple[Record, List[Group]]]]:
    """A sub-block group's (or similar) flat children list, if it's purely
    a sequence of [Record, zero-or-more trailing Group nodes] repeated --
    the documented "cell record immediately followed by its own Cell
    Children group(s)" pattern. Returns None the moment a node doesn't fit
    (e.g. two Records with no Group between some other node in between)."""
    result: List[Tuple[Record, List[Group]]] = []
    i, n = 0, len(children)
    while i < n:
        node = children[i]
        if not isinstance(node, Record):
            return None
        trailing: List[Group] = []
        j = i + 1
        while j < n and isinstance(children[j], Group):
            trailing.append(children[j])
            j += 1
        result.append((node, trailing))
        i = j
    return result


def _classify_world_children(children) -> Optional[Tuple[List[Tuple[Record, List[Group]]], List[Group]]]:
    """A World Children (group_type=1) group's flat children list, split
    into (leading_units, blocks): leading_units is any [Record, trailing
    Group(s)] appearing before the first Exterior Cell Block (group_type=4)
    -- the worldspace's own persistent cell, when present -- and blocks is
    the ordered list of Exterior Cell Block groups themselves. Returns None
    if anything shows up out of that order (a bare Record after a block
    has already started, or an unrecognized node)."""
    leading: List[Tuple[Record, List[Group]]] = []
    blocks: List[Group] = []
    seen_block = False
    i, n = 0, len(children)
    while i < n:
        node = children[i]
        if isinstance(node, Group) and node.group_type == 4:
            seen_block = True
            blocks.append(node)
            i += 1
            continue
        if seen_block:
            return None
        if isinstance(node, Record):
            trailing: List[Group] = []
            j = i + 1
            while j < n and isinstance(children[j], Group) and children[j].group_type != 4:
                trailing.append(children[j])
                j += 1
            leading.append((node, trailing))
            i = j
            continue
        return None
    return leading, blocks


class MergeEngine:
    _SCAN_MAX_SUBRECORD_SIZE = 1024 * 1024

    def __init__(self, output_filename: str, master_search_folders: Optional[List[str]] = None,
                 rename_map_preload: Optional[Dict[tuple, int]] = None,
                 rename_map_meta: Optional[dict] = None,
                 consumed_plugin_redirects: Optional[Dict[tuple, tuple]] = None,
                 preserve_base_formids: bool = False,
                 drop_masters: Optional[List[str]] = None,
                 own_start: int = 0x800,
                 fill_free_ids: bool = False):
        """rename_map_preload/rename_map_meta (both optional, both None by
        default): the two pieces esp/renamemap.load_rename_map() returns
        for a rename-map file from an EARLIER merge of this same (or an
        extended) source set -- see that module's docstring for why this
        exists (keeping a chained/re-merged job's FormIDs stable enough
        for already-shipped downstream patches to keep working). Passing
        only one of the two doesn't make sense; main.run_merge always
        passes both together or neither.

        consumed_plugin_redirects (optional, None by default): the table
        esp/renamemap.load_consumed_redirects() returns from one or more
        rename-map files written by DIFFERENT, earlier merge jobs in the
        same session -- for the DIFFERENT problem of THIS job's own
        sources mastering a plugin that one of THOSE jobs consumed/merged
        away (see that function's docstring). Every reference this job
        would otherwise resolve to that now-gone external master gets
        transparently redirected to the record it became in whichever job
        consumed it (see _resolve_with_redirect).

        preserve_base_formids (optional, False by default -- every prior
        MERGEnasty release's only behavior is unaffected unless this is
        explicitly turned on): when True, `sources[0]` (the FIRST source
        passed to merge()) is treated as "the base plugin" whose own
        records keep their EXACT original FormID (index byte and local_id
        both) instead of being renumbered like every other source's own
        records. This is for "merge patches INTO an existing master"
        (rather than "combine N mods into one brand-new plugin") --
        anything that already masters the base plugin by filename needs
        its FormIDs to keep meaning the same thing after the merge. Name
        the merge's output the same as the base plugin's own filename (see
        report.base_formids_preserved) so those existing references
        actually keep resolving -- this flag alone only keeps the
        FormIDs stable, it doesn't rename anything. See merge()'s opening
        section for the mechanism (a preloaded identity mapping, and the
        base plugin's own masters seeded first so its self-index byte
        can't shift)."""
        self.output_filename = output_filename
        self.master_table = MergedMasterTable()
        self.allocator = OwnRecordAllocator(start=own_start, fill_free_ids=fill_free_ids)
        if rename_map_preload:
            self.allocator.preload(rename_map_preload)
        self._rename_map_meta = rename_map_meta
        self._preserve_base_formids = preserve_base_formids
        self._drop_masters = {norm(m) for m in (drop_masters or [])}
        self._preserve_base_norm: Optional[str] = None
        self._preserve_base_self_idx: Optional[int] = None
        self._consumed_redirects: Dict[tuple, tuple] = consumed_plugin_redirects or {}
        self._consumed_plugin_names = {src for (src, _local_id) in self._consumed_redirects}
        self._redirects_reported: set = set()
        self.report = MergeReport()
        self.master_lookup: Optional[MasterLookup] = (
            MasterLookup(master_search_folders) if master_search_folders else None
        )
        self._scan_candidates: List[Tuple["_SourceContext", str, bytes, bytes, List[Subrecord], int, tuple]] = []

    def _resolve_with_redirect(self, ctx: "_SourceContext", form_id: int) -> Optional[ResolvedLocal]:
        """Wraps ctx.resolve_formid() and applies consumed_plugin_redirects
        (see __init__) when the result is a reference to an EXTERNAL
        master. Only ever touches an external (is_own=False) resolution --
        a source's own records are never redirected, since the redirect
        table is keyed by (some OTHER job's source filename, that job's
        own local_id), which can't collide with THIS job's own records.

        The only two places a FormID is ever resolved (_remap_closure,
        _target_key) both call this instead of ctx.resolve_formid()
        directly, so a redirect applies everywhere consistently: an
        external reference, a record's own identity if it happens to be an
        override of the now-redirected file, structural (CELL/WRLD)
        content, everything."""
        resolved = ctx.resolve_formid(form_id)
        if resolved is None or resolved.is_own:
            return resolved
        redirect = self._consumed_redirects.get((resolved.origin, resolved.local_id))
        if redirect is None:
            return resolved
        target_filename, target_local_id = redirect
        dedupe_key = (resolved.origin, resolved.local_id)
        if dedupe_key not in self._redirects_reported:
            self._redirects_reported.add(dedupe_key)
            self.report.consumed_plugin_redirects_used.append(
                f"{resolved.origin}:{resolved.local_id:06X} -> {target_filename}:{target_local_id:06X} "
                f"(consumed by another merge job; first seen via {ctx.filename})."
            )
        return ResolvedLocal(origin=norm(target_filename), local_id=target_local_id, is_own=False)

    def _own_self_index(self, origin_norm: str) -> int:
        return len(self.master_table.masters)

    def _remap_closure(self, ctx: "_SourceContext"):
        merged_names = ctx.merged_names

        def remap(raw_form_id: int) -> int:
            if raw_form_id == 0:
                return 0
            resolved = self._resolve_with_redirect(ctx, raw_form_id)
            if resolved is None:
                return 0
            if _is_internal(resolved.origin, merged_names):
                new_local = self.allocator.lookup(resolved.origin, resolved.local_id)
                if new_local is None:
                    new_local = self.allocator.assign(resolved.origin, resolved.local_id)
                return (self._own_self_index(resolved.origin) << 24) | new_local
            else:
                idx = self.master_table.index_of(resolved.origin)
                if idx is None:
                    idx = self.master_table.add(resolved.origin)
                return (idx << 24) | resolved.local_id

        return remap

    def _target_key(self, ctx: "_SourceContext", rec: Record):
        resolved = self._resolve_with_redirect(ctx, rec.form_id)
        if resolved is None:
            return None
        if _is_internal(resolved.origin, ctx.merged_names):
            return ("OWN", resolved.origin, resolved.local_id)
        return ("MASTER", resolved.origin, resolved.local_id)

    def _new_form_id(self, target_key) -> int:
        kind = target_key[0]
        if kind == "OWN":
            _, origin, local_id = target_key
            new_local = self.allocator.lookup(origin, local_id)
            if new_local is None:
                new_local = self.allocator.assign(origin, local_id)
            return (self._own_self_index(origin) << 24) | new_local
        else:
            _, origin, local_id = target_key
            idx = self.master_table.index_of(origin)
            if idx is None:
                idx = self.master_table.add(origin)
            return (idx << 24) | local_id

    def _fix_subrecords(self, ctx: "_SourceContext", rec: Record, record_findings: bool = True) -> Record:
        """record_findings=False is for a record that will never itself be
        part of the merged output (currently: only a baseline master record
        read purely for delta-merge comparison, see _delta_merge_record) --
        it still needs its FormID-bearing fields correctly resolved into
        the merged output's numbering (so a byte-for-byte diff against a
        real source's version is apples-to-apples), but it must NOT be
        able to add itself to report.vmad_fragments_unverified or the
        stale-reference scan candidates: those sections describe risk in
        THIS merge's output, and a vanilla/DLC baseline record isn't in
        the output at all (delta merging only ever copies specific already
        -diffed subrecord VALUES out of it, never the record itself)."""
        remap = self._remap_closure(ctx)
        new_subs: List[Subrecord] = []
        for s in rec.subrecords:
            new_data, understood = fieldmap.fix_record(rec.type, s.code, s.data, remap)
            changed = 0
            handled = ()
            xedit = None
            if understood is None:
                xedit = xeditschema.formid_offsets(rec.type, s.code, s.data)
            if xedit is not None:
                cert, cand = xedit
                new_data, changed = self._certain_remap(ctx, new_data, s.data, cert, remap)
                listed_offs, extra_offs = fieldmap.schema_offsets_split(rec.type, s.code, len(s.data))
                taken = set(cert)
                extra = [o for o in sorted(set(cand) | set(listed_offs)) if o not in taken]
                if extra:
                    new_data, changed2, handled2 = self._validated_external_remap(
                        ctx, rec.type, s.code, new_data, remap, offsets=extra, raw=s.data, return_handled=True)
                    changed += changed2
                    handled = tuple(cert) + handled2
                else:
                    handled = tuple(cert)
                if cert and record_findings:
                    self.report.xedit_fields_remapped += 1
            elif understood is None:
                listed_offs, extra_offs = fieldmap.schema_offsets_split(rec.type, s.code, len(s.data))
                if listed_offs or extra_offs:
                    new_data, changed, handled = self._validated_external_remap(
                        ctx, rec.type, s.code, new_data, remap, offsets=listed_offs, raw=s.data,
                        trust_unknown_owner=True, return_handled=True)
                    if extra_offs:
                        new_data, changed2, handled2 = self._validated_external_remap(
                            ctx, rec.type, s.code, new_data, remap, offsets=extra_offs, raw=s.data,
                            return_handled=True)
                        changed += changed2
                        handled = handled + handled2
                    if handled and record_findings:
                        self.report.schema_fields_remapped += 1
                else:
                    new_data, changed = self._validated_external_remap(ctx, rec.type, s.code, new_data, remap)
            if changed and record_findings:
                k = f"{rec.type.decode('ascii', 'replace')} {s.code.decode('ascii', 'replace')}"
                self.report.validated_external_remaps[k] = self.report.validated_external_remaps.get(k, 0) + changed
            if record_findings:
                if s.code == b"VMAD" and understood is False:
                    self.report.vmad_fragments_unverified.append(_record_label(rec))
                if understood is None and xedit is None and not changed and 4 <= len(s.data) <= self._SCAN_MAX_SUBRECORD_SIZE:
                    self._scan_candidates.append(
                        (ctx, _record_label(rec), s.code, new_data, new_subs, len(new_subs), handled))
            new_subs.append(Subrecord(s.code, new_data))
        return Record(rec.type, rec.flags, rec.form_id, rec.revision, rec.version, rec.unknown, new_subs)

    def _certain_remap(self, ctx: "_SourceContext", data: bytes, raw: bytes, offsets, remap):
        masters = ctx.plugin.masters
        out = None
        changed = 0
        for off in offsets:
            if off + 4 > len(raw):
                continue
            (val,) = struct.unpack_from("<I", raw, off)
            if val == 0 or (val >> 24) > len(masters):
                continue
            if (val >> 24) == len(masters):
                ids = self._owned_local_ids(ctx.norm)
                if ids is not None and (val & MASK_LOW) not in ids:
                    continue
            new_val = remap(val)
            if new_val == val:
                continue
            if out is None:
                out = bytearray(data)
            struct.pack_into("<I", out, off, new_val)
            changed += 1
        return (bytes(out) if out is not None else data), changed

    _NO_HEURISTIC_CODES = {b"EDID", b"FULL", b"DESC", b"OBND", b"MHDT", b"XCLL", b"NVNM", b"NVMI", b"NVPP",
                           b"VHGT", b"VNML", b"VCLR", b"BTXT", b"ATXT", b"VTXT", b"XCLC", b"MODT", b"MO2T",
                           b"MO3T", b"MO4T", b"MO5T", b"XXXX", b"ONAM", b"OFST", b"CLSZ", b"XPWR"}
    _NO_HEURISTIC_TYPES = {b"LAND", b"NAVM", b"NAVI", b"TES4"}

    def _owned_local_ids(self, origin_norm: str):
        cache = self.__dict__.setdefault("_owned_cache", {})
        if origin_norm in cache:
            return cache[origin_norm]
        ids = None
        src = self.__dict__.get("_source_plugins", {}).get(origin_norm)
        if src is not None:
            own = len(src.masters)
            ids = {r.form_id & MASK_LOW for r in src.iter_records() if (r.form_id >> 24) == own}
        elif self.master_lookup is not None:
            plugin = self.master_lookup.get_owning_plugin(origin_norm)
            if plugin is not None:
                own = len(plugin.masters)
                ids = {r.form_id & MASK_LOW for r in plugin.iter_records() if (r.form_id >> 24) == own}
        cache[origin_norm] = ids
        return ids

    def _validated_external_remap(self, ctx: "_SourceContext", rtype: bytes, code: bytes, data: bytes, remap,
                                  offsets=None, raw=None, trust_unknown_owner=False, return_handled=False):
        """For a subrecord fieldmap.py doesn't parse (or the function
        parameters of a CTDA): fix every 4-byte-aligned value that is an
        exact, existing FormID of one of the source's masters, of another
        merged source, or of the source itself, read from the ORIGINAL
        bytes so a value is never remapped twice. A value only counts if
        that plugin really owns a record at that local ID (>= 0x800), so
        plain numbers, floats and text don't qualify. Fixing own records
        here, before any delta merge or conflict resolution rebuilds the
        subrecord list, is what keeps them from surviving as stale IDs."""
        if offsets is None:
            if rtype in self._NO_HEURISTIC_TYPES or code in self._NO_HEURISTIC_CODES:
                return (data, 0, ()) if return_handled else (data, 0)
            if len(data) < 4 or len(data) > self._SCAN_MAX_SUBRECORD_SIZE:
                return (data, 0, ()) if return_handled else (data, 0)
            if data.endswith(b"\x00") and all(32 <= b < 127 or b in (9, 10, 13) for b in data[:-1]):
                return (data, 0, ()) if return_handled else (data, 0)
            offsets = range(0, len(data) - 3, 4)
        src = raw if raw is not None else data
        masters = ctx.plugin.masters
        out = None
        changed = 0
        handled = []
        for off in offsets:
            if off + 4 > len(src):
                continue
            (val,) = struct.unpack_from("<I", src, off)
            idx, local = val >> 24, val & MASK_LOW
            if idx > len(masters) or local == 0 or (local < 0x800 and idx == 0):
                continue
            owner = ctx.norm if idx == len(masters) else norm(masters[idx])
            ids = self._owned_local_ids(owner)
            if ids is None and trust_unknown_owner and idx < len(masters):
                pass
            elif not ids or local not in ids:
                continue
            handled.append(off)
            new_val = remap(val)
            if new_val == val:
                continue
            if out is None:
                out = bytearray(data)
            struct.pack_into("<I", out, off, new_val)
            changed += 1
        if return_handled:
            return (bytes(out) if out is not None else data), changed, tuple(handled)
        return (bytes(out) if out is not None else data), changed

    def _fix_record_tree(self, ctx: "_SourceContext", node):
        """Recursively apply reference fixing to every record in a subtree
        (used for CELL/WRLD subtrees taken wholesale from one source).

        Two things a flat-merged record gets via _resolve_conflict that a
        structural (CELL/WRLD) record must ALSO get, since it's landing in
        the exact same merged file: its own FormID needs remapping into the
        merged output's numbering (a source that only mastered Fallout4.esm
        keeps using its own "self" index otherwise, which now silently
        means something else once the merged master list has more entries
        -- this was bug: a merged WRLD override coming out with the wrong
        master index), and any Group directly organizing that record by its
        FormID (group_type 1/6/8/9/10 -- World/Cell Children groups, see
        below) needs its label updated to match, or the label and the
        record it's meant to describe go out of sync.
        """
        if isinstance(node, Group):
            label = node.label
            if node.group_type in _FORMID_LABEL_GROUP_TYPES and len(label) == 4:
                (raw,) = struct.unpack("<I", label)
                if raw != 0:
                    new_raw = self._remap_closure(ctx)(raw)
                    if new_raw != raw:
                        label = struct.pack("<I", new_raw)
            return Group(label, node.group_type, node.timestamp, node.vc_info, node.unknown,
                         [self._fix_record_tree(ctx, c) for c in node.children])
        else:
            fixed = self._fix_subrecords(ctx, node)
            target_key = self._target_key(ctx, node)
            new_form_id = self._new_form_id(target_key) if target_key is not None else node.form_id
            return Record(fixed.type, fixed.flags, new_form_id, fixed.revision,
                          fixed.version, fixed.unknown, fixed.subrecords)

    def _rebuild_cell_forest_children(self, sub_contribs, block_type: int, sub_type: int
                                       ) -> Optional[List]:
        """Shared engine for both interior CELL merging (block_type=2,
        sub_type=3) and one worldspace's exterior-cell merging (block_type=4,
        sub_type=5, called from _merge_worldspaces).

        sub_contribs: list of (ctx, leading_units, blocks) per contributing
        source -- leading_units is [(record, trailing_groups)] appearing
        before any block group (a worldspace's own persistent cell; always
        empty for the interior-CELL case), blocks is that source's list of
        block-type Group nodes.

        Flattens every individual cell across every contributor, resolves
        a cell touched by more than one source through the exact same
        conflict/delta-merge machinery any other record type gets
        (_resolve_conflict) -- so two sources changing *different* fields
        of the same cell both survive, same as anywhere else in this tool
        -- and only falls back to last-source-wins for the one part that
        genuinely can't be safely spliced: a cell's own placed-object
        ("Cell Children") content, exactly as this project has always
        scoped that limitation (see this module's top docstring). Cells
        only one source touches are entirely unaffected by any other
        source's cells, which is the actual bug fix here: previously ANY
        second source touching the same top-level CELL/WRLD label caused
        the whole label's content to come from one source only, even when
        every individual cell they touched was completely different.

        Returns None if any contributor's block/sub-block/cell-unit shape
        doesn't confidently parse (see the module-level helpers above) --
        caller falls back to the old whole-subtree-last-wins behavior.
        """
        flat: List[Tuple["_SourceContext", tuple, Record, List[Group]]] = []
        for ctx, leading_units, blocks in sub_contribs:
            for rec, trailing in leading_units:
                flat.append((ctx, ("leading",), rec, trailing))
            for block in blocks:
                subblocks = _typed_children(block, sub_type)
                if subblocks is None:
                    return None
                for sub in subblocks:
                    units = _flat_cell_units(sub.children)
                    if units is None:
                        return None
                    for rec, trailing in units:
                        flat.append((ctx, ("block", block.label, sub.label), rec, trailing))

        by_key: Dict[tuple, List[Tuple["_SourceContext", tuple, Record, List[Group]]]] = {}
        order: List[tuple] = []
        for ctx, location, rec, trailing in flat:
            key = self._target_key(ctx, rec)
            if key is None:
                key = object()
            if key not in by_key:
                by_key[key] = []
                order.append(key)
            by_key[key].append((ctx, location, rec, trailing))

        leading_out: List[Tuple[Record, List[Group]]] = []
        block_map: Dict[bytes, Dict[bytes, List[Tuple[Record, List[Group]]]]] = {}

        for key in order:
            entries = by_key[key]
            if len(entries) == 1:
                ctx, location, rec, trailing = entries[0]
                final_rec = self._fix_record_tree(ctx, rec)
                final_trailing = [self._fix_record_tree(ctx, g) for g in trailing]
            else:
                ctx_recs = [(ctx, rec) for ctx, _, rec, _ in entries]
                final_rec = self._resolve_conflict(key, ctx_recs)
                last_ctx, location, _, last_trailing = entries[-1]
                spliced = self._splice_cell_children(final_rec, [(c, t) for c, _, _, t in entries])
                if spliced is not None:
                    final_trailing = spliced
                    if sum(1 for _, _, _, t in entries if t) > 1:
                        self.report.cell_children_spliced.append(
                            f"{_record_label(final_rec)} -- placed-object content from "
                            f"{', '.join(c.filename for c, _, _, t in entries if t)} spliced reference-by-reference.")
                    spliced_ok = True
                else:
                    final_trailing = [self._fix_record_tree(last_ctx, g) for g in last_trailing]
                    spliced_ok = False
                if not spliced_ok and any(trailing for _, _, _, trailing in entries):
                    self.report.structural_conflicts.append(
                        f"{_record_label(final_rec)} -- placed-object content (this cell's own children) "
                        f"modified by {len(entries)} of the merged plugins "
                        f"({', '.join(c.filename for c, _, _, _ in entries)}); used {last_ctx.filename}'s "
                        f"version in full. Review this cell in xEdit if the others' placed-object edits "
                        f"to it mattered."
                    )

            if location[0] == "leading":
                leading_out.append((final_rec, final_trailing))
            else:
                _, block_label, sub_label = location
                block_map.setdefault(block_label, {}).setdefault(sub_label, []).append(
                    (final_rec, final_trailing))

        children: List = []
        for rec, trailing in leading_out:
            children.append(rec)
            children.extend(trailing)
        for block_label in sorted(block_map.keys()):
            sub_children_out: List[Group] = []
            for sub_label in sorted(block_map[block_label].keys()):
                cell_children: List = []
                for rec, trailing in sorted(block_map[block_label][sub_label], key=lambda u: u[0].form_id):
                    cell_children.append(rec)
                    cell_children.extend(trailing)
                sub_children_out.append(Group(sub_label, sub_type, 0, 0, 0, cell_children))
            children.append(Group(block_label, block_type, 0, 0, 0, sub_children_out))
        return children

    def _splice_cell_children(self, final_cell: Record, entries) -> Optional[List[Group]]:
        cell_label = struct.pack("<I", final_cell.form_id)
        per_key: Dict[tuple, List[Tuple["_SourceContext", Record, int]]] = {}
        order: List[tuple] = []
        any_children = False
        for ctx, trailing in entries:
            for g in trailing:
                if not (isinstance(g, Group) and g.group_type == 6):
                    return None
                for sub in g.children:
                    if not (isinstance(sub, Group) and sub.group_type in (8, 9, 10)):
                        return None
                    for rec in sub.children:
                        if not isinstance(rec, Record):
                            return None
                        any_children = True
                        key = self._target_key(ctx, rec)
                        if key is None:
                            return None
                        if key not in per_key:
                            per_key[key] = []
                            order.append(key)
                        per_key[key].append((ctx, rec, sub.group_type))
        if not any_children:
            return []
        by_type: Dict[int, List[Record]] = {}
        for key in order:
            items = per_key[key]
            gtype = items[-1][2]
            if len(items) == 1:
                ctx, rec, _ = items[0]
                out = self._fix_record_tree(ctx, rec)
            else:
                out = self._resolve_conflict(key, [(c, r) for c, r, _ in items])
            by_type.setdefault(gtype, []).append(out)
        subs = [Group(cell_label, t, 0, 0, 0, sorted(by_type[t], key=lambda r: r.form_id)) for t in sorted(by_type)]
        return [Group(cell_label, 6, 0, 0, 0, subs)]

    def _merge_interior_cells(self, contribs: List[Tuple["_SourceContext", Group]]) -> Optional[Group]:
        """Fine-grained merge for the top-level "CELL" group (interior
        cells) when more than one source contributes one -- see
        _rebuild_cell_forest_children. Interior cells sit directly under
        Interior Cell Block(2)/Sub-Block(3) groups with no "leading" units,
        unlike a worldspace's World Children group."""
        sub_contribs = []
        for ctx, grp in contribs:
            blocks = _typed_children(grp, 2)
            if blocks is None:
                return None
            sub_contribs.append((ctx, [], blocks))
        children = self._rebuild_cell_forest_children(sub_contribs, block_type=2, sub_type=3)
        if children is None:
            return None
        return Group(b"CELL", 0, 0, 0, 0, children)

    def _merge_worldspaces(self, contribs: List[Tuple["_SourceContext", Group]]) -> Optional[Group]:
        """Fine-grained merge for the top-level "WRLD" group when more than
        one source contributes one. Splits into per-worldspace units first
        (a worldspace only one source touches is completely unaffected by
        any other source's worldspaces or cells); only a worldspace two or
        more sources BOTH touch goes through the deeper exterior-cell merge
        in _rebuild_cell_forest_children."""
        per_source_units: List[Tuple["_SourceContext", List[Tuple[Record, Optional[Group]]]]] = []
        for ctx, grp in contribs:
            units: List[Tuple[Record, Optional[Group]]] = []
            children = grp.children
            i, n = 0, len(children)
            while i < n:
                node = children[i]
                if not isinstance(node, Record):
                    return None
                wgroup = None
                j = i + 1
                if j < n and isinstance(children[j], Group) and children[j].group_type == 1:
                    wgroup = children[j]
                    j += 1
                units.append((node, wgroup))
                i = j
            per_source_units.append((ctx, units))

        by_key: Dict[tuple, List[Tuple["_SourceContext", Record, Optional[Group]]]] = {}
        order: List[tuple] = []
        for ctx, units in per_source_units:
            for wrld_rec, wgroup in units:
                key = self._target_key(ctx, wrld_rec)
                if key is None:
                    key = object()
                if key not in by_key:
                    by_key[key] = []
                    order.append(key)
                by_key[key].append((ctx, wrld_rec, wgroup))

        final_units: List[Tuple[Record, Optional[Group]]] = []
        for key in order:
            entries = by_key[key]
            if len(entries) == 1:
                ctx, wrld_rec, wgroup = entries[0]
                final_rec = self._fix_record_tree(ctx, wrld_rec)
                final_wgroup = self._fix_record_tree(ctx, wgroup) if wgroup is not None else None
                final_units.append((final_rec, final_wgroup))
                continue

            ctx_recs = [(ctx, wrld_rec) for ctx, wrld_rec, _ in entries]
            final_rec = self._resolve_conflict(key, ctx_recs)

            sub_contribs = []
            parseable = True
            for ctx, _, wgroup in entries:
                if wgroup is None:
                    continue
                classified = _classify_world_children(wgroup.children)
                if classified is None:
                    parseable = False
                    break
                leading, blocks = classified
                sub_contribs.append((ctx, leading, blocks))

            rebuilt_children = None
            if parseable and sub_contribs:
                rebuilt_children = self._rebuild_cell_forest_children(sub_contribs, block_type=4, sub_type=5)

            if rebuilt_children is None:
                last_ctx, _, last_wgroup = entries[-1]
                final_wgroup = self._fix_record_tree(last_ctx, last_wgroup) if last_wgroup is not None else None
                if any(wgroup is not None for _, _, wgroup in entries):
                    self.report.structural_conflicts.append(
                        f"{_record_label(final_rec)} -- exterior-cell content modified by {len(entries)} of "
                        f"the merged plugins ({', '.join(c.filename for c, _, _ in entries)}); its shape "
                        f"wasn't one this tool could confidently split cell-by-cell, so "
                        f"{last_ctx.filename}'s version was used in full. Review this worldspace in xEdit "
                        f"if the others' cell edits mattered."
                    )
            else:
                final_wgroup = Group(struct.pack("<I", final_rec.form_id), 1, 0, 0, 0, rebuilt_children)

            final_units.append((final_rec, final_wgroup))

        out_children: List = []
        for rec, wgroup in sorted(final_units, key=lambda u: u[0].form_id):
            out_children.append(rec)
            if wgroup is not None:
                out_children.append(wgroup)
        return Group(b"WRLD", 0, 0, 0, 0, out_children)

    def _deep_merge_lvl(self, rtype: bytes, winner: Record, contributors: List[Record]) -> Record:
        seen_order: List[bytes] = []
        seen_order_set = set()
        max_count: Counter = Counter()
        naive_sum_total = 0
        for rec in contributors:
            this_rec_counts: Counter = Counter()
            for s in rec.subrecords:
                if s.code == b"LVLO":
                    this_rec_counts[s.data] += 1
                    naive_sum_total += 1
                    if s.data not in seen_order_set:
                        seen_order_set.add(s.data)
                        seen_order.append(s.data)
            for entry, count in this_rec_counts.items():
                if count > max_count[entry]:
                    max_count[entry] = count
        merged_entries: List[bytes] = []
        for entry in seen_order:
            merged_entries.extend([entry] * max_count[entry])
        if len(merged_entries) < naive_sum_total:
            self.report.leveled_list_entries_deduped += naive_sum_total - len(merged_entries)
        if len(merged_entries) > 255:
            self.report.possible_stale_refs.append(
                f"{_record_label(winner)} -- deep-merging produced {len(merged_entries)} leveled-list "
                f"entries (already de-duplicated against entries the merged mods share), but LLCT can "
                f"only count up to 255; entries beyond the first 255 were dropped. Review this list in "
                f"xEdit -- that many genuinely distinct entries usually means several of the merged mods "
                f"add substantial content to the same list."
            )

        out_subs: List[Subrecord] = []
        inserted = False
        for s in winner.subrecords:
            if s.code == b"LVLO":
                continue
            if s.code == b"LLCT":
                out_subs.append(Subrecord(b"LLCT", bytes([min(len(merged_entries), 255)])))
                for e in merged_entries[:255]:
                    out_subs.append(Subrecord(b"LVLO", e))
                inserted = True
                continue
            out_subs.append(s)
        if not inserted:
            out_subs.append(Subrecord(b"LLCT", bytes([min(len(merged_entries), 255)])))
            for e in merged_entries[:255]:
                out_subs.append(Subrecord(b"LVLO", e))
        return Record(winner.type, winner.flags, winner.form_id, winner.revision,
                      winner.version, winner.unknown, out_subs)

    def _deep_merge_flst(self, winner: Record, contributors: List[Record]) -> Record:
        out_subs: List[Subrecord] = []
        for s in winner.subrecords:
            if s.code != b"LNAM":
                out_subs.append(s)
        seen = []
        seen_values = set()
        for rec in contributors:
            for s in rec.subrecords:
                if s.code == b"LNAM":
                    if s.data not in seen_values:
                        seen_values.add(s.data)
                        seen.append(s.data)
        result: List[Subrecord] = []
        inserted = False
        for s in out_subs:
            result.append(s)
            if s.code == b"EDID" and not inserted:
                for data in seen:
                    result.append(Subrecord(b"LNAM", data))
                inserted = True
        if not inserted:
            for data in seen:
                result.append(Subrecord(b"LNAM", data))
        return Record(winner.type, winner.flags, winner.form_id, winner.revision,
                      winner.version, winner.unknown, result)

    def _union_keywords(self, winner: Record, contributors: List[Record]) -> Record:
        if winner.type == b"INNR":
            return winner
        if any(sum(s.code == b"KWDA" for s in rec.subrecords) > 1 for rec in contributors):
            return winner
        has_kwda = any(s.code == b"KWDA" for s in winner.subrecords)
        if not has_kwda:
            return winner
        all_words: List[int] = []
        seen_raw = set()
        for rec in contributors:
            for s in rec.subrecords:
                if s.code == b"KWDA" and len(s.data) % 4 == 0:
                    for i in range(0, len(s.data), 4):
                        raw = s.data[i:i + 4]
                        if raw not in seen_raw:
                            seen_raw.add(raw)
                            all_words.append(raw)
        if not all_words:
            return winner
        new_subs = []
        for s in winner.subrecords:
            if s.code == b"KSIZ":
                new_subs.append(Subrecord(b"KSIZ", struct.pack("<I", len(all_words))))
            elif s.code == b"KWDA":
                new_subs.append(Subrecord(b"KWDA", b"".join(all_words)))
            else:
                new_subs.append(s)
        return Record(winner.type, winner.flags, winner.form_id, winner.revision,
                      winner.version, winner.unknown, new_subs)

    def merge(self, sources: List[Tuple[str, Plugin]]) -> Plugin:
        merged_names = {norm(fn) for fn, _ in sources}
        self._merged_names = merged_names
        self._parent_of = {}
        contexts = [_SourceContext(fn, pl, merged_names) for fn, pl in sources]
        self._source_plugins = {norm(fn): pl for fn, pl in sources}
        self.report.sources = [fn for fn, _ in sources]

        if self._preserve_base_formids and sources:
            base_fn, base_plugin = sources[0]
            base_norm = norm(base_fn)
            for m in base_plugin.masters:
                self.master_table.add(m)
            base_self_idx = len(base_plugin.masters)
            identity_map = {}
            for rec in base_plugin.iter_records():
                if (rec.form_id >> 24) == base_self_idx:
                    identity_map[(base_norm, rec.form_id & MASK_LOW)] = rec.form_id & MASK_LOW
            self.allocator.preload(identity_map)
            self._preserve_base_norm = base_norm
            self._preserve_base_self_idx = base_self_idx
            self._preserved_base_locals = {v for v in identity_map.values()}
            self.report.base_formids_preserved = (
                f"Base plugin's own FormIDs preserved: {base_fn} ({len(identity_map)} record(s) kept at "
                f"their original FormID, not renumbered). Name this merge's output \"{base_fn}\" (the "
                f"same filename) so any existing plugin that already masters {base_fn} keeps resolving "
                f"these records correctly."
            )

        for ctx in contexts:
            for m in ctx.plugin.masters:
                m_norm = norm(m)
                if m_norm in self._drop_masters:
                    continue
                if m_norm not in merged_names and m_norm not in self._consumed_plugin_names:
                    self.master_table.add(m)
        for target_filename, _target_local_id in self._consumed_redirects.values():
            self.master_table.add(target_filename)

        contributions: Dict[tuple, List[Tuple[_SourceContext, Record]]] = {}
        order: List[tuple] = []
        type_of_key: Dict[tuple, bytes] = {}

        structural_by_label: Dict[bytes, List[Tuple[_SourceContext, Group]]] = {}

        for ctx in contexts:
            for grp in ctx.plugin.top_groups:
                if grp.label in STRUCTURAL_TYPES:
                    structural_by_label.setdefault(grp.label, []).append((ctx, grp))
                    continue
                for child in grp.children:
                    self._collect_flat(ctx, child, contributions, order, type_of_key, None)

        self.report.total_input_records = sum(len(v) for v in contributions.values())

        output_groups_by_type: Dict[bytes, List[Record]] = {}
        quest_kids: Dict[int, List[Record]] = {}
        topic_kids: Dict[int, List[Record]] = {}
        for key in order:
            recs = contributions[key]
            final_rec = self._resolve_conflict(key, recs)
            rtype = type_of_key[key]
            parent = self._parent_of.get(key)
            if rtype in _QUEST_CHILD_TYPES and parent is not None:
                pfid = self._new_form_id(parent[1])
                (topic_kids if rtype == b"INFO" else quest_kids).setdefault(pfid, []).append(final_rec)
                continue
            if rtype in _QUEST_CHILD_TYPES:
                self.report.structural_conflicts.append(
                    f"{_record_label(final_rec)}: {rtype.decode()} found outside a quest/topic children group; "
                    f"left in a top-level group. Check it in xEdit.")
            output_groups_by_type.setdefault(rtype, []).append(final_rec)

        top_groups: List[Group] = []
        for rtype, recs in output_groups_by_type.items():
            if rtype == b"QUST":
                continue
            top_groups.append(Group(rtype, 0, 0, 0, 0, sorted(recs, key=lambda r: r.form_id)))
        quests = {r.form_id: r for r in output_groups_by_type.get(b"QUST", [])}
        if quests or quest_kids:
            qchildren = []
            for qfid in sorted(set(quests) | set(quest_kids)):
                if qfid in quests:
                    qchildren.append(quests[qfid])
                kids = []
                for rec in sorted(quest_kids.get(qfid, []), key=lambda r: r.form_id):
                    if rec.type == b"DIAL":
                        infos = topic_kids.pop(rec.form_id, [])
                        kids.append(_with_tifc(rec, len(infos)))
                        if infos:
                            kids.append(Group(struct.pack("<I", rec.form_id), 7, 0, 0, 0, infos))
                    else:
                        kids.append(rec)
                if kids:
                    qchildren.append(Group(struct.pack("<I", qfid), 10, 0, 0, 0, kids))
            top_groups.append(Group(b"QUST", 0, 0, 0, 0, qchildren))
        for dfid in topic_kids:
            self.report.structural_conflicts.append(
                f"{len(topic_kids[dfid])} INFO record(s) belong to topic {dfid:08X}, which is not in the merge; "
                f"they were dropped. Add the topic (DIAL) override to a source plugin.")

        for label, contribs in structural_by_label.items():
            if len(contribs) == 1:
                ctx, grp = contribs[0]
                top_groups.append(self._fix_record_tree(ctx, grp))
                continue

            merged_group = None
            if label == b"CELL":
                merged_group = self._merge_interior_cells(contribs)
            elif label == b"WRLD":
                merged_group = self._merge_worldspaces(contribs)

            if merged_group is not None:
                top_groups.append(merged_group)
            else:
                self.report.structural_conflicts.append(
                    f"{label.decode()}: modified by {len(contribs)} of the merged plugins "
                    f"({', '.join(c.filename for c, _ in contribs)}); its shape wasn't one this tool "
                    f"could confidently split cell-by-cell, so the last one's version was used in full. "
                    f"Review this in xEdit if the others' cell/worldspace edits mattered."
                )
                ctx, grp = contribs[-1]
                top_groups.append(self._fix_record_tree(ctx, grp))

        top_groups.sort(key=lambda g: _top_order_key(g.label))
        if structural_by_label:
            self.report.cell_worldspace_labels = sorted(label.decode() for label in structural_by_label)

        self.report.max_own_local_id = self.allocator.max_assigned
        self.report.new_records_renumbered = len(self.allocator)
        self.report.output_record_count = sum(_count_records(g) for g in top_groups)

        self._fix_preserved_base_index(top_groups)
        self._scan_for_stale_refs()

        if self._rename_map_meta is not None:
            self._check_rename_map_stability()
        for m in self.master_table.masters:
            if norm(m) in self._drop_masters:
                self.report.possible_stale_refs.append(
                    f"{m} was asked to be dropped but is still referenced, so it was kept as a master"
                )

        header = self._build_header(sources, self.report.output_record_count)
        return Plugin(header=header, masters=list(self.master_table.masters),
                      top_groups=top_groups, filename=self.output_filename)

    def fragment_rename_map(self, sources: List[Tuple[str, Plugin]]) -> Dict[str, Dict[str, str]]:
        """Call after merge() has run. Returns
        {source_filename: {old_8hex_formid: new_8hex_formid}} for every
        record that source authored itself (every one the allocator gave a
        fresh id to -- which, since MERGEnasty always renumbers a source's
        own records rather than only on collision, is *all* of them).

        Not used to rename fragment .pex files: the fragment script name
        (e.g. QF_SomeQuest_0400B9F4) is stored as a string in the record's
        VMAD and the engine loads the script by that name, so the original
        file name is what keeps working after renumbering. main.py passes
        fragment_rename_maps=None to merge_assets for that reason. The map
        is still useful as an old->new FormID table for the .pex
        stale-reference scan and for reports.
        """
        new_self_idx = len(self.master_table.masters)
        result: Dict[str, Dict[str, str]] = {}
        for fn, pl in sources:
            source_norm = norm(fn)
            source_self_idx = len(pl.masters)
            mapping: Dict[str, str] = {}
            for src, old_local, new_local in self.allocator.items():
                if src != source_norm:
                    continue
                old_full = (source_self_idx << 24) | old_local
                new_full = (new_self_idx << 24) | new_local
                if old_full != new_full:
                    mapping[f"{old_full:08X}"] = f"{new_full:08X}"
            if mapping:
                result[fn] = mapping
        return result

    _STRING_CODES = {b"EDID", b"FULL", b"DESC", b"NNAM", b"ITXT", b"MODL", b"ICON", b"MICO", b"RNAM", b"SNAM", b"TNAM", b"BTXT", b"UNAM", b"ANAM", b"ONAM", b"WNAM", b"XNAM", b"MOD2", b"MOD3", b"MOD4", b"MOD5", b"SHRT", b"DMDL", b"EPF2", b"NAM1", b"NAM2"}

    def _fix_preserved_base_index(self, top_groups) -> None:
        old = self._preserve_base_self_idx
        locals_ = getattr(self, "_preserved_base_locals", None)
        new = len(self.master_table.masters)
        if old is None or not locals_ or old == new:
            return
        if old >= new:
            return
        master_name = self.master_table.masters[old]
        master_locals = None
        if self.master_lookup is not None:
            mp = self.master_lookup.get_owning_plugin(norm(master_name))
            if mp is not None:
                own = len(mp.masters)
                master_locals = {r.form_id & MASK_LOW for r in mp.iter_records() if (r.form_id >> 24) == own}
        if master_locals is None:
            self.report.structural_conflicts.append(
                f"Base plugin self-index moved from {old:02X} to {new:02X}; {master_name} could not be read from the "
                f"master search folders, so references inside unparsed fields were not checked. Pass the game Data "
                f"folder as a master search folder and re-run.")
            return
        cand = {(old << 24) | l: (new << 24) | l for l in locals_ if l not in master_locals}
        if not cand:
            return
        keys = [k.to_bytes(4, "little") for k in cand]
        fixed = 0

        def fix_rec(r):
            nonlocal fixed
            changed = False
            subs = []
            for sr in r.subrecords:
                d = sr.data
                if sr.code in self._STRING_CODES or len(d) < 4 or not any(k in d for k in keys):
                    subs.append(sr)
                    continue
                if fieldmap.fix_record(r.type, sr.code, d, lambda f: f)[1] is True:
                    subs.append(sr)
                    continue
                b = bytearray(d)
                offs = xeditschema.formid_offsets(r.type, sr.code, bytes(d))
                if offs is not None:
                    for o in list(offs[0]) + list(offs[1]):
                        if o + 4 <= len(b):
                            v = int.from_bytes(b[o:o + 4], "little")
                            if v in cand:
                                b[o:o + 4] = cand[v].to_bytes(4, "little")
                                fixed += 1
                                changed = True
                    subs.append(Subrecord(sr.code, bytes(b)))
                    continue
                i = 0
                while i <= len(b) - 4:
                    v = int.from_bytes(b[i:i + 4], "little")
                    if v in cand:
                        b[i:i + 4] = cand[v].to_bytes(4, "little")
                        fixed += 1
                        changed = True
                        i += 4
                    else:
                        i += 1
                subs.append(Subrecord(sr.code, bytes(b)))
            if not changed:
                return r
            return Record(r.type, r.flags, r.form_id, r.revision, r.version, r.unknown, subs)

        def walk(g):
            g.children = [walk(c) if isinstance(c, Group) else fix_rec(c) for c in g.children]
            return g

        for g in top_groups:
            walk(g)
        if fixed:
            self.report.structural_conflicts.append(
                f"Base plugin {self._preserve_base_norm}: {fixed} reference(s) to its own records inside fields MERGEnasty "
                f"doesn't parse still used its old self-index {old:02X} (now {master_name}); rewritten to the merged "
                f"plugin's self-index {new:02X}. Only values whose record does not exist in {master_name} were changed.")

    def _scan_for_stale_refs(self) -> None:
        """The "final safety net" promised in this module's docstring --
        and, since the PALADIN-comparison bug report that prompted this,
        an active fix rather than just a flag.

        fieldmap.fix_record() returns understood=None for any subrecord
        type it doesn't specifically recognize -- for most of FO4's ~250
        record types, that's most of their subrecords. Those bytes are
        otherwise carried into the merged output completely untouched,
        which is the right call for a value we can't confidently identify
        (guessing at an unknown layout risks corrupting it) -- but a
        self-reference (a FormID inside one of these unrecognized fields
        pointing at ANOTHER record from the *same source*) is a case we
        CAN identify with confidence after the fact: once every source's
        own records have been renumbered (self.allocator is fully
        populated), we know the exact finite set of (old FormID -> new
        FormID) pairs for that source, and can check for the old value's
        exact 4-byte little-endian encoding anywhere in the raw bytes we
        left alone. An exact match against one of those specific,
        already-known-valid old values is safe to correct outright --
        real comparison testing against a working merge (PALADIN) showed
        this is common enough (self-references are by far the most common
        kind of cross-reference within a single mod's own new content)
        that leaving it as a "please check manually" flag produced
        thousands of genuinely broken references per merge, which is a
        correctness bug this project's own "detect, don't guess" standard
        doesn't excuse: an EXACT match isn't a guess.

        Deliberately scoped to a source's OWN renumbered records only
        (reusing the exact same old->new table fragment_rename_map()
        already computes and this session's tests already verified) --
        never to external-master FormIDs, whose index byte + local id are
        much smaller, far more generic-looking numbers that would turn
        this into a false-positive machine against ordinary small integers
        (counts, flags, short distances) embedded in unrelated data. That
        narrower, riskier case still isn't attempted -- it's the same
        false-positive concern this method already existed to avoid, just
        for a different kind of reference.
        """
        if not self._scan_candidates:
            return
        new_self_idx = len(self.master_table.masters)
        tables: Dict[str, Dict[int, int]] = {}
        flagged: set = set()
        for ctx, label, code, raw, subs_list, idx, handled in self._scan_candidates:
            source_norm = ctx.norm
            table = tables.get(source_norm)
            if table is None:
                source_self_idx = len(ctx.plugin.masters)
                table = {}
                for src, old_local, new_local in self.allocator.items():
                    if src != source_norm:
                        continue
                    old_full = (source_self_idx << 24) | old_local
                    new_full = (new_self_idx << 24) | new_local
                    if old_full != new_full:
                        table[old_full] = new_full
                tables[source_norm] = table
            if not table:
                continue
            out = None
            first_match = None
            if code in _SCAN_SKIP_CODES:
                continue
            for offset in range(0, len(raw) - 3):
                if handled and any(abs(offset - h) < 4 for h in handled):
                    continue
                (val,) = struct.unpack_from("<I", raw, offset)
                match = table.get(val)
                if match is not None and offset % 4 and (val & MASK_LOW) < 0x1000:
                    match = None
                if match is not None:
                    if out is None:
                        out = bytearray(raw)
                    struct.pack_into("<I", out, offset, match)
                    if first_match is None:
                        first_match = (val, match)
            if out is None:
                continue
            subs_list[idx] = Subrecord(code, bytes(out))
            code_str = code.decode("ascii", "replace")
            dedupe_key = (label, code_str)
            if dedupe_key in flagged:
                continue
            flagged.add(dedupe_key)
            val, match = first_match
            self.report.possible_stale_refs.append(
                f"{label} -- its {code_str} subrecord (a type MERGEnasty doesn't parse) contained "
                f"{ctx.filename}'s OLD FormID {val:08X}; automatically corrected to {match:08X} "
                f"(other occurrences of this same record/subrecord type were corrected the same way "
                f"without a separate line each)."
            )

    def _check_rename_map_stability(self) -> None:
        """Only called when a rename-map file from an earlier run was
        supplied (see __init__'s rename_map_meta). Records already seen in
        that earlier run kept the exact same local_id this run (that's
        what OwnRecordAllocator.preload does) -- but a record's own
        self-index byte is `len(self.master_table.masters)`, recomputed
        fresh every run, so if this run's external master list doesn't
        match the one the loaded map was built against (a new external
        master got pulled in, one dropped out, or they ended up in a
        different order), every owned record's FULL FormID has still
        shifted regardless of local_id stability. Say plainly which case
        this run landed in rather than letting the rename map's mere
        presence imply a guarantee it can't always keep -- see
        esp/renamemap.py's module docstring."""
        prior_masters = self._rename_map_meta.get("external_masters") or []
        prior_norm = [norm(m) for m in prior_masters]
        current_norm = [norm(m) for m in self.master_table.masters]
        if prior_norm == current_norm:
            self.report.rename_map_status = (
                "Rename map loaded and matches: this run's external master list is identical to the one "
                "the loaded rename map was built from, so every record's FULL FormID (not just its "
                "local_id) came out identical to the earlier run wherever the same record was seen "
                "before -- a patch already built against that earlier output should still be compatible."
            )
        else:
            self.report.rename_map_status = (
                "Rename map loaded, but this run's external master list differs from the one the loaded "
                "rename map was built from (a master was added, removed, or reordered). Each record's own "
                "local_id was still kept stable wherever the same record was seen before, but the merged "
                "plugin's OWN self-index byte has shifted -- so full FormIDs are NOT guaranteed to match "
                "the earlier run, and a patch already built against that earlier output will need to be "
                "re-checked or rebuilt against this new one."
            )

    def rename_map_export_data(self) -> dict:
        """Call after merge() has run. Returns the JSON-serializable
        rename-map structure for THIS run (see esp/renamemap.py) -- pass
        it (or a file written from it) back in as the next chained merge's
        rename_map_meta/rename_map_preload to keep this run's FormID
        assignments stable across that later re-merge."""
        from . import renamemap
        return renamemap.build_rename_map(self.allocator, self.output_filename, self.master_table.masters)

    def _collect_flat(self, ctx, child, contributions, order, type_of_key, parent=None):
        if isinstance(child, Group):
            if child.group_type in (7, 10):
                (raw,) = struct.unpack("<I", child.label)
                resolved = self._resolve_with_redirect(ctx, raw)
                if resolved is not None:
                    kind = "OWN" if _is_internal(resolved.origin, ctx.merged_names) else "MASTER"
                    parent = (child.group_type, (kind, resolved.origin, resolved.local_id))
            for gc in child.children:
                self._collect_flat(ctx, gc, contributions, order, type_of_key, parent)
            return
        rec = child
        key = self._target_key(ctx, rec)
        if key is None:
            return
        if parent is not None and rec.type in _QUEST_CHILD_TYPES:
            self._parent_of[key] = parent
        if key not in contributions:
            contributions[key] = []
            order.append(key)
            type_of_key[key] = rec.type
        contributions[key].append((ctx, rec))

    def _delta_merge_record(self, key, baseline: Record, baseline_plugin: Optional[Plugin],
                             fixed: List[Tuple["_SourceContext", Record]], winner: Record) -> Optional[Record]:
        """3-way, subrecord-level merge: for every subrecord CODE that
        appears at most once in the baseline AND at most once in every
        contributing source, keep whichever source(s) actually changed it
        relative to the baseline, instead of blindly taking the
        last-loaded source's entire record. This is what lets two mods
        that each change a *different* field of the same overridden
        record (one retunes damage, another retitles it) both survive,
        instead of one silently losing to "last plugin wins".

        A subrecord code that repeats (multiple CTDA conditions, say)
        isn't diffed -- safely position-matching a variable-length
        repeated list needs real per-record-type schema knowledge this
        codebase deliberately doesn't claim to have (see fieldmap.py's own
        docstring on why it only implements a curated, verified subset) --
        so repeating codes, and _DELTA_EXCLUDED_CODES, are carried through
        from `winner` exactly as they always were.

        Returns the merged Record, or None if nothing actually differs
        from `winner` (letting the caller fall back to ordinary
        last-wins disclosure, so a delta merge is only ever reported when
        it genuinely changed something).
        """
        if baseline_plugin is None:
            return None
        baseline_ctx = _SourceContext(baseline_plugin.filename or key[1], baseline_plugin, self._merged_names)
        baseline_fixed = self._fix_subrecords(baseline_ctx, baseline, record_findings=False)

        def occurrences(rec: Record, code: bytes) -> List[bytes]:
            return [s.data for s in rec.subrecords if s.code == code]

        base_codes = [s.code for s in baseline_fixed.subrecords]
        if all([s.code for s in rec.subrecords] == base_codes for _, rec in fixed) and \
                [s.code for s in winner.subrecords] == base_codes:
            out_subs: List[Subrecord] = []
            for idx, code in enumerate(base_codes):
                if code in _DELTA_EXCLUDED_CODES:
                    out_subs.append(winner.subrecords[idx])
                    continue
                base_val = baseline_fixed.subrecords[idx].data
                src_vals = [rec.subrecords[idx].data for _, rec in fixed]
                layout = fieldmap.STRUCT_FIELD_LAYOUTS.get((winner.type, code))
                if layout is not None and base_codes.count(code) == 1:
                    expected_len = sum(length for _, _, length in layout)
                    if len(base_val) == expected_len and all(len(v) == expected_len for v in src_vals):
                        merged_val, field_conflicts = self._resolve_struct_fields(layout, base_val, src_vals, fixed)
                        for field_name, changers, kept_filename in field_conflicts:
                            self.report.delta_merge_field_conflicts.append(
                                f"{_record_label(winner)} -- {code.decode('ascii', 'replace')}."
                                f"{field_name}: {', '.join(changers)} each changed this field "
                                f"differently; kept {kept_filename}'s version."
                            )
                        out_subs.append(Subrecord(code, merged_val))
                        continue
                changed = [(i, v) for i, v in enumerate(src_vals) if _cmp_norm(code, v) != _cmp_norm(code, base_val)]
                if not changed:
                    out_subs.append(Subrecord(code, base_val))
                    continue
                if len({_cmp_norm(code, v) for _, v in changed}) > 1 and winner.type == b"CELL" and \
                        code in (b"XCLC", b"XCLR"):
                    combined = _combine_cell_field(code, base_val, [v for _, v in changed])
                    if combined is not None:
                        out_subs.append(Subrecord(code, combined))
                        self.report.cell_lists_combined.append(
                            f"{_record_label(winner)} -- {code.decode('ascii', 'replace')}: combined "
                            f"{', '.join(sorted({fixed[i][0].filename for i, _ in changed}))}'s edits against the baseline")
                        continue
                if len({_cmp_norm(code, v) for _, v in changed}) > 1:
                    changers = sorted({fixed[i][0].filename for i, _ in changed})
                    self.report.delta_merge_field_conflicts.append(
                        f"{_record_label(winner)} -- {code.decode('ascii', 'replace')} subrecord #{idx}: "
                        f"{', '.join(changers)} each changed this field differently; kept "
                        f"{fixed[changed[-1][0]][0].filename}'s version."
                    )
                out_subs.append(Subrecord(code, changed[-1][1]))
            merged = Record(winner.type, winner.flags, winner.form_id, winner.revision,
                            winner.version, winner.unknown, out_subs)
            if merged.raw_payload() == winner.raw_payload():
                return None
            changers = sorted({c.filename for c, _ in fixed})
            self.report.delta_merges.append(
                f"{_record_label(merged)} -- combined field-level changes from {', '.join(changers)} "
                f"(baseline: {baseline_plugin.filename or key[1]}; position-matched, identical subrecord layout)"
            )
            return merged

        seen_codes = set()
        all_codes: List[bytes] = []
        for s in baseline_fixed.subrecords:
            if s.code not in seen_codes:
                seen_codes.add(s.code)
                all_codes.append(s.code)
        for _, rec in fixed:
            for s in rec.subrecords:
                if s.code not in seen_codes:
                    seen_codes.add(s.code)
                    all_codes.append(s.code)

        resolved: Dict[bytes, List[bytes]] = {}
        for code in all_codes:
            if code in _DELTA_EXCLUDED_CODES:
                continue
            base_occ = occurrences(baseline_fixed, code)
            src_occs = [occurrences(rec, code) for _, rec in fixed]
            if len(base_occ) > 1 or any(len(o) > 1 for o in src_occs):
                continue
            base_val = base_occ[0] if base_occ else None
            src_vals = [(occ[0] if occ else None) for occ in src_occs]

            layout = fieldmap.STRUCT_FIELD_LAYOUTS.get((winner.type, code))
            if layout is not None and base_val is not None:
                expected_len = sum(length for _, _, length in layout)
                if len(base_val) == expected_len and all(
                        v is None or len(v) == expected_len for v in src_vals):
                    merged_val, field_conflicts = self._resolve_struct_fields(
                        layout, base_val, src_vals, fixed)
                    resolved[code] = [merged_val]
                    for field_name, changers, kept_filename in field_conflicts:
                        self.report.delta_merge_field_conflicts.append(
                            f"{_record_label(winner)} -- {code.decode('ascii', 'replace')}."
                            f"{field_name}: {', '.join(changers)} each changed this field "
                            f"differently; kept {kept_filename}'s version."
                        )
                    continue

            changed = [(i, v) for i, v in enumerate(src_vals)
                       if v is None or base_val is None or _cmp_norm(code, v) != _cmp_norm(code, base_val)]
            changed = [(i, v) for i, v in changed if v != base_val]
            if not changed:
                resolved[code] = [base_val] if base_val is not None else []
                continue
            distinct_new_vals = {(_cmp_norm(code, v) if v is not None else None) for _, v in changed}
            if len(distinct_new_vals) > 1 and winner.type == b"CELL" and code in _PRECOMBINE_CODES:
                self.report.delta_merge_field_conflicts.append(
                    f"{_record_label(winner)} -- {code.decode('ascii', 'replace')}: precombine/previs data from "
                    f"{', '.join(sorted({fixed[i][0].filename for i, _ in changed}))} cannot be combined; the last one's "
                    f"set was kept whole. Rebuild precombines and previs for this cell before shipping.")
            if len(distinct_new_vals) > 1 and winner.type == b"CELL" and code in (b"XCLC", b"XCLR"):
                combined = _combine_cell_field(code, base_val, [v for _, v in changed])
                if combined is not None:
                    resolved[code] = [combined]
                    self.report.cell_lists_combined.append(
                        f"{_record_label(winner)} -- {code.decode('ascii', 'replace')}: combined "
                        f"{', '.join(sorted({fixed[i][0].filename for i, _ in changed}))}'s edits against the baseline")
                    continue
            _, last_val = changed[-1]
            resolved[code] = [last_val] if last_val is not None else []
            if len(distinct_new_vals) > 1:
                changers = sorted({fixed[i][0].filename for i, _ in changed})
                self.report.delta_merge_field_conflicts.append(
                    f"{_record_label(winner)} -- {code.decode('ascii', 'replace')} subrecord: "
                    f"{', '.join(changers)} each changed this field differently; kept "
                    f"{fixed[changed[-1][0]][0].filename}'s version."
                )

        out: List[Subrecord] = []
        emitted = set()
        for s in winner.subrecords:
            if s.code in resolved:
                if s.code in emitted:
                    continue
                emitted.add(s.code)
                for val in resolved[s.code]:
                    out.append(Subrecord(s.code, val))
            else:
                out.append(s)
        for code, vals in resolved.items():
            if code not in emitted and vals:
                pos = _insert_position(out, code, [baseline_fixed] + [rec for _, rec in fixed])
                out[pos:pos] = [Subrecord(code, val) for val in vals]

        merged = Record(winner.type, winner.flags, winner.form_id, winner.revision,
                         winner.version, winner.unknown, out)
        if merged.raw_payload() == winner.raw_payload():
            return None
        changers = sorted({c.filename for c, _ in fixed})
        baseline_label = baseline_plugin.filename or key[1]
        self.report.delta_merges.append(
            f"{_record_label(merged)} -- combined field-level changes from {', '.join(changers)} "
            f"(baseline: {baseline_label})"
        )
        return merged

    def _resolve_struct_fields(self, layout: List[Tuple[str, int, int]], base_val: bytes,
                                src_vals: List[Optional[bytes]],
                                fixed: List[Tuple["_SourceContext", Record]]
                                ) -> Tuple[bytes, List[Tuple[str, List[str], str]]]:
        """Same 3-way "keep whichever source(s) actually changed it" logic
        as the per-subrecord loop in _delta_merge_record, just scoped to
        one registered field inside a struct subrecord (see
        fieldmap.STRUCT_FIELD_LAYOUTS) instead of the whole subrecord.

        Returns (recombined struct bytes, conflicts), where conflicts is
        (field_name, sorted_changer_filenames, kept_filename) for every
        field two-or-more sources changed to DIFFERENT values -- the
        caller reports these the same way a whole-subrecord conflict is
        reported, just naming the specific field."""
        out = bytearray(base_val)
        conflicts: List[Tuple[str, List[str], str]] = []
        for field_name, offset, length in layout:
            base_field = base_val[offset:offset + length]
            changed: List[Tuple[int, bytes]] = []
            for i, sv in enumerate(src_vals):
                if sv is None:
                    continue
                field_val = sv[offset:offset + length]
                if field_val != base_field:
                    changed.append((i, field_val))
            if not changed:
                continue
            distinct = {v for _, v in changed}
            last_idx, last_val = changed[-1]
            out[offset:offset + length] = last_val
            if len(distinct) > 1:
                changers = sorted({fixed[i][0].filename for i, _ in changed})
                conflicts.append((field_name, changers, fixed[last_idx][0].filename))
        return bytes(out), conflicts

    def _resolve_conflict(self, key, ctx_recs: List[Tuple["_SourceContext", Record]]) -> Record:
        rtype = ctx_recs[0][1].type
        fixed = [(ctx, self._fix_subrecords(ctx, rec)) for ctx, rec in ctx_recs]
        winner_ctx, winner = fixed[-1]

        if len(fixed) > 1:
            distinct_payloads = {r.raw_payload() for _, r in fixed}
            if len(distinct_payloads) == 1:
                self.report.identical_duplicates_dropped += len(fixed) - 1
            else:
                if rtype in DEEP_MERGE_TYPES:
                    if rtype == b"FLST":
                        winner = self._deep_merge_flst(winner, [r for _, r in fixed])
                    elif rtype == b"NAVI":
                        winner = self._deep_merge_navi(winner, [r for _, r in fixed])
                    else:
                        winner = self._deep_merge_lvl(rtype, winner, [r for _, r in fixed])
                    self.report.deep_merges.append(
                        f"{_record_label(winner)} -- combined entries from "
                        f"{', '.join(c.filename for c, _ in fixed)}"
                    )
                else:
                    winner = self._union_keywords(winner, [r for _, r in fixed])
                    delta_winner = None
                    if key[0] == "MASTER" and self.master_lookup is not None:
                        baseline = self.master_lookup.get_baseline(key[1], key[2])
                        if baseline is not None:
                            baseline_plugin = self.master_lookup.get_owning_plugin(key[1])
                            delta_winner = self._delta_merge_record(key, baseline, baseline_plugin, fixed, winner)
                        else:
                            self.report.delta_merge_no_baseline.append(
                                f"{_record_label(winner)} -- baseline ({key[1]}) not found/readable in the "
                                f"master search folder(s); used last-loaded-source-wins for this record instead."
                            )
                    if delta_winner is not None:
                        winner = delta_winner
                    else:
                        self.report.conflicts_overridden.append(
                            f"{_record_label(winner)} -- {ctx_recs[-1][0].filename} overrides "
                            f"{', '.join(c.filename for c, _ in ctx_recs[:-1])}"
                        )

        new_form_id = self._new_form_id(key)
        return Record(winner.type, winner.flags, new_form_id, winner.revision,
                      winner.version, winner.unknown, winner.subrecords)

    def _deep_merge_navi(self, winner: Record, contributors: List[Record]) -> Record:
        """The navmesh info map (NAVI) is combined by the engine across
        every loaded file, and each override only carries the NVMI entries
        for the navmeshes that file adds or edits. Two merged sources that
        both override NAVI therefore need the union of their NVMI entries,
        keyed by navmesh FormID (the first 4 bytes, already remapped), with
        the later source winning per navmesh. NVPP and other single fields
        come from the winner."""
        by_mesh: Dict[bytes, bytes] = {}
        order: List[bytes] = []
        for rec in contributors:
            for s in rec.subrecords:
                if s.code == b"NVMI" and len(s.data) >= 4:
                    k = s.data[:4]
                    if k not in by_mesh:
                        order.append(k)
                    by_mesh[k] = s.data
        out: List[Subrecord] = []
        inserted = False
        for s in winner.subrecords:
            if s.code == b"NVMI":
                if not inserted:
                    out.extend(Subrecord(b"NVMI", by_mesh[k]) for k in order)
                    inserted = True
                continue
            if s.code == b"NVPP" and not inserted:
                out.extend(Subrecord(b"NVMI", by_mesh[k]) for k in order)
                inserted = True
            out.append(s)
        if not inserted:
            out.extend(Subrecord(b"NVMI", by_mesh[k]) for k in order)
        return Record(winner.type, winner.flags, winner.form_id, winner.revision,
                      winner.version, winner.unknown, out)

    FLAG_LOCALIZED = 0x00000080

    def _build_header(self, sources: List[Tuple[str, Plugin]], num_records: int) -> Record:
        subs: List[Subrecord] = []
        hedr = struct.pack("<fII", 1.0, num_records, (len(self.master_table.masters) << 24) | (self.allocator.max_assigned + 1))
        subs.append(Subrecord(b"HEDR", hedr))
        subs.append(Subrecord(b"CNAM", b"kcissicknasty\x00"))
        for m in self.master_table.masters:
            subs.append(Subrecord(b"MAST", m.encode("cp1252", "replace") + b"\x00"))
            subs.append(Subrecord(b"DATA", struct.pack("<Q", 0)))

        localized_sources = [fn for fn, pl in sources if pl.header.flags & self.FLAG_LOCALIZED]
        if localized_sources:
            self.report.possible_stale_refs.append(
                f"LOCALIZED STRINGS: {', '.join(localized_sources)} use the localized-strings flag "
                f"(text stored by ID in .STRINGS/.DLSTRINGS/.ILSTRINGS rather than inline). MERGEnasty "
                f"carries the string files over but does not renumber string IDs, so the merged plugin "
                f"is written WITHOUT the localized flag -- text from these specific source(s) may not "
                f"display correctly. Review with xEdit before shipping this merge."
            )
        flags = 0x00000000
        return Record(b"TES4", flags, 0, 0, 0, 0, subs)


def _xcri_parts(data: bytes):
    meshes, slots = struct.unpack_from("<II", data, 0)
    start = 8 + meshes * 4
    if slots % 2 or start + slots * 4 != len(data):
        return None
    mesh_list = list(struct.unpack_from("<%dI" % meshes, data, 8)) if meshes else []
    refs = [struct.unpack_from("<II", data, start + i * 8) for i in range(slots // 2)]
    return mesh_list, refs


def _merge_set(base, versions):
    """Order-preserving 3-way set merge: everything the baseline had,
    minus what any version removed, plus what any version added."""
    base_set = set(base)
    removed = set()
    added = []
    for v in versions:
        vs = set(v)
        removed |= base_set - vs
        for x in v:
            if x not in base_set and x not in added:
                added.append(x)
    return [x for x in base if x not in removed] + added


def _combine_cell_field(code: bytes, base_val: Optional[bytes], vals: List[Optional[bytes]]) -> Optional[bytes]:
    """Combine several sources' edits to one CELL list field relative to
    the baseline, instead of keeping only the last source's copy:
    XPRI (previs reference index) and XCRI (combined reference index:
    meshes and (reference, mesh) pairs) are merged as sets, so a
    reference one mod pulled out of a precombine stays out even when
    another mod pulled out a different one; XCLC keeps the grid and
    takes each land-hide flag bit from the last source that changed it."""
    if base_val is None or any(v is None for v in vals):
        return None
    try:
        if code in (b"XPRI", b"XCLR"):
            if len(base_val) % 4 or any(len(v) % 4 for v in vals):
                return None
            unpack = lambda d: list(struct.unpack("<%dI" % (len(d) // 4), d))
            merged = _merge_set(unpack(base_val), [unpack(v) for v in vals])
            return struct.pack("<%dI" % len(merged), *merged)
        if code == b"XCRI":
            base_p = _xcri_parts(base_val)
            parts = [_xcri_parts(v) for v in vals]
            if base_p is None or any(p is None for p in parts):
                return None
            meshes = _merge_set(base_p[0], [p[0] for p in parts])
            base_refs = dict(base_p[1])
            result = dict(base_refs)
            order = [r for r, _ in base_p[1]]
            for p in parts:
                vd = dict(p[1])
                for r in base_refs:
                    if r not in vd:
                        result.pop(r, None)
                for r, mh in p[1]:
                    if base_refs.get(r) != mh:
                        result[r] = mh
                        if r not in order:
                            order.append(r)
            refs = [(r, result[r]) for r in order if r in result]
            out = struct.pack("<II", len(meshes), len(refs) * 2)
            out += struct.pack("<%dI" % len(meshes), *meshes) if meshes else b""
            for r, mh in refs:
                out += struct.pack("<II", r, mh)
            return out
        if code == b"XCLC":
            if len(base_val) != 12 or any(len(v) != 12 for v in vals):
                return None
            if any(v[:8] != base_val[:8] for v in vals):
                return None
            (bf,) = struct.unpack_from("<I", base_val, 8)
            res = bf
            for v in vals:
                (f,) = struct.unpack_from("<I", v, 8)
                diff = f ^ bf
                res = (res & ~diff) | (f & diff)
            return base_val[:8] + struct.pack("<I", res)
    except struct.error:
        return None
    return None


def _count_records(node) -> int:
    if isinstance(node, Group):
        return sum(_count_records(c) for c in node.children)
    return 1

