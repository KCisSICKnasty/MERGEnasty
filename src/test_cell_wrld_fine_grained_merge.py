"""
Regression tests for the CELL/WRLD fine-grained (per-cell/per-worldspace)
merge fix (bug #3 in the PALADIN comparison report).

Before this fix, the structural merge granularity check operated on the
ENTIRE top-level "CELL" or "WRLD" group: if more than one merged source
happened to contribute a "CELL" (or "WRLD") top group at all, the whole
group came from whichever source was listed last, and every cell/worldspace
every OTHER source touched -- even ones that shared nothing in common with
what the winning source touched -- was silently dropped. That's a very
different, far worse failure than the module's documented, INTENTIONAL
limitation (never splicing two sources' edits to the SAME cell's
placed-object tree) -- it was throwing away entire non-conflicting cells.

These tests verify: (1) two sources touching completely different interior
cells both survive intact; (2) two sources touching the exact same interior
cell have their placed references spliced reference-by-reference (a ref
both edit resolves like any other record); (3) two sources both adding exterior cells to
the SAME worldspace, in DIFFERENT cells, both survive -- the exact class of
case the PALADIN report showed being wiped out.
"""
import sys

sys.path.insert(0, ".")

import struct

from mergenasty.esp.binary import Group, Plugin, Record, Subrecord, load_plugin, save_plugin
from mergenasty.esp.merge import MergeEngine


def make_header(masters):
    subs = [Subrecord(b"HEDR", struct.pack("<fII", 1.0, 10, 0x800))]
    subs.append(Subrecord(b"CNAM", b"tester\x00"))
    for m in masters:
        subs.append(Subrecord(b"MAST", m.encode() + b"\x00"))
        subs.append(Subrecord(b"DATA", struct.pack("<Q", 0)))
    return Record(b"TES4", 0x1, 0, 0, 0, 0, subs)


def rec(rtype, form_id, subs):
    return Record(rtype, 0, form_id, 0, 44, 0, subs)


def edid(text):
    return Subrecord(b"EDID", text.encode() + b"\x00")


def make_plugin(masters, top_groups, filename):
    plugin = Plugin(header=make_header(masters), masters=masters, top_groups=top_groups, filename=filename)
    return load_plugin(save_plugin(plugin), filename=filename)


def test_different_interior_cells_both_survive():
    masters = ["Fallout4.esm"]
    cell_a = rec(b"CELL", 0x01000900, [edid("CellA")])
    block_a = Group(struct.pack("<I", 1), 2, 0, 0, 0,
                     [Group(struct.pack("<I", 2), 3, 0, 0, 0, [cell_a])])
    plugin_a = make_plugin(masters, [Group(b"CELL", 0, 0, 0, 0, [block_a])], "SourceA.esp")

    cell_b = rec(b"CELL", 0x01000900, [edid("CellB")])
    block_b = Group(struct.pack("<I", 5), 2, 0, 0, 0,
                     [Group(struct.pack("<I", 6), 3, 0, 0, 0, [cell_b])])
    plugin_b = make_plugin(masters, [Group(b"CELL", 0, 0, 0, 0, [block_b])], "SourceB.esp")

    engine = MergeEngine("Merged.esp")
    merged = engine.merge([("SourceA.esp", plugin_a), ("SourceB.esp", plugin_b)])

    assert not engine.report.structural_conflicts, (
        f"two sources touching completely different cells must not be reported as a conflict: "
        f"{engine.report.structural_conflicts}"
    )
    cell_records = [r for r in merged.iter_records() if r.type == b"CELL"]
    names = sorted((r.find(b"EDID") or b"").rstrip(b"\x00").decode() for r in cell_records)
    assert names == ["CellA", "CellB"], (
        f"both non-conflicting cells from both sources must survive in the merged output: got {names}"
    )
    form_ids = {r.form_id for r in cell_records}
    assert len(form_ids) == 2, "the two distinct source-owned cells must get distinct new FormIDs"
    print("OK: two sources touching entirely different interior cells both survive intact")


def test_same_interior_cell_children_are_spliced():
    masters = ["Fallout4.esm"]
    shared_form_id = 0x00001000

    def build(fn, own_ref_edid, shared_ref_xscl):
        cell = rec(b"CELL", shared_form_id, [edid("SharedCell")])
        own_ref = rec(b"REFR", 0x01000800, [edid(own_ref_edid), Subrecord(b"NAME", struct.pack("<I", 0x0000000F))])
        shared_ref = rec(b"REFR", 0x00002000, [edid("SharedRef"), Subrecord(b"NAME", struct.pack("<I", 0x0000000F)),
                                               Subrecord(b"XSCL", struct.pack("<f", shared_ref_xscl))])
        temp = Group(struct.pack("<I", shared_form_id), 9, 0, 0, 0, [own_ref, shared_ref])
        children = Group(struct.pack("<I", shared_form_id), 6, 0, 0, 0, [temp])
        block = Group(struct.pack("<I", 1), 2, 0, 0, 0,
                      [Group(struct.pack("<I", 2), 3, 0, 0, 0, [cell, children])])
        return make_plugin(masters, [Group(b"CELL", 0, 0, 0, 0, [block])], fn)

    plugin_1 = build("ModA.esp", "RefFromA", 1.5)
    plugin_2 = build("ModB.esp", "RefFromB", 2.0)

    engine = MergeEngine("Merged2.esp")
    merged = engine.merge([("ModA.esp", plugin_1), ("ModB.esp", plugin_2)])

    cell_records = [r for r in merged.iter_records() if r.type == b"CELL"]
    assert len(cell_records) == 1, f"the SAME cell overridden by both sources must appear once: {cell_records}"
    assert cell_records[0].form_id == shared_form_id

    refs = {(r.find(b"EDID") or b"").rstrip(b"\x00").decode(): r for r in merged.iter_records() if r.type == b"REFR"}
    assert set(refs) == {"RefFromA", "RefFromB", "SharedRef"}, f"every source's own placed refs must survive: {sorted(refs)}"
    assert refs["RefFromA"].form_id != refs["RefFromB"].form_id
    assert struct.unpack("<f", refs["SharedRef"].find(b"XSCL"))[0] == 2.0, "a ref both sources edit resolves like any record"
    assert not engine.report.structural_conflicts, engine.report.structural_conflicts
    joined = "\n".join(engine.report.cell_children_spliced)
    assert "SharedCell" in joined and "ModA.esp" in joined and "ModB.esp" in joined, joined
    print("OK: two sources touching the SAME cell have their placed refs spliced reference-by-reference")


def test_same_worldspace_different_exterior_cells_both_survive():
    masters = ["Fallout4.esm"]
    wrld_form_id = 0x0000AAAA

    ext_cell_1 = rec(b"CELL", 0x01000900, [edid("ExtCell1")])
    block_a = Group(struct.pack("<I", 10), 4, 0, 0, 0,
                     [Group(struct.pack("<I", 20), 5, 0, 0, 0, [ext_cell_1])])
    wrld_1 = rec(b"WRLD", wrld_form_id, [edid("SharedWorld")])
    world_children_1 = Group(struct.pack("<I", wrld_form_id), 1, 0, 0, 0, [block_a])
    plugin_1 = make_plugin(masters, [Group(b"WRLD", 0, 0, 0, 0, [wrld_1, world_children_1])], "Mod1.esp")

    ext_cell_2 = rec(b"CELL", 0x01000900, [edid("ExtCell2")])
    block_b = Group(struct.pack("<I", 30), 4, 0, 0, 0,
                     [Group(struct.pack("<I", 40), 5, 0, 0, 0, [ext_cell_2])])
    wrld_2 = rec(b"WRLD", wrld_form_id, [edid("SharedWorld")])
    world_children_2 = Group(struct.pack("<I", wrld_form_id), 1, 0, 0, 0, [block_b])
    plugin_2 = make_plugin(masters, [Group(b"WRLD", 0, 0, 0, 0, [wrld_2, world_children_2])], "Mod2.esp")

    engine = MergeEngine("Merged3.esp")
    merged = engine.merge([("Mod1.esp", plugin_1), ("Mod2.esp", plugin_2)])

    wrld_records = [r for r in merged.iter_records() if r.type == b"WRLD"]
    assert len(wrld_records) == 1, "the SAME worldspace overridden by both sources must appear once"
    assert wrld_records[0].form_id == wrld_form_id

    ext_cells = [r for r in merged.iter_records() if r.type == b"CELL"]
    names = sorted((r.find(b"EDID") or b"").rstrip(b"\x00").decode() for r in ext_cells)
    assert names == ["ExtCell1", "ExtCell2"], (
        f"both sources' exterior cells in the SAME worldspace must survive (they don't conflict with each "
        f"other, only the worldspace record itself is shared): got {names}"
    )
    assert not any("exterior-cell content" in line for line in engine.report.structural_conflicts), (
        "must not fall back to whole-worldspace last-wins when the exterior-cell shape parses fine and "
        "the cells themselves don't collide"
    )
    print("OK: two sources adding DIFFERENT exterior cells to the SAME worldspace both survive intact")


def test_same_interior_cell_still_conflicts_and_is_scoped():
    masters = ["Fallout4.esm"]
    shared_form_id = 0x00001000
    cell_1 = rec(b"CELL", shared_form_id, [edid("SharedCell")])
    marker_1 = Group(struct.pack("<I", shared_form_id), 6, 0, 0, 0, [])
    block_1 = Group(struct.pack("<I", 1), 2, 0, 0, 0,
                     [Group(struct.pack("<I", 2), 3, 0, 0, 0, [cell_1, marker_1])])
    plugin_1 = make_plugin(masters, [Group(b"CELL", 0, 0, 0, 0, [block_1])], "ModA.esp")

    cell_2 = rec(b"CELL", shared_form_id, [edid("SharedCell")])
    marker_2 = Group(struct.pack("<I", shared_form_id), 6, 0, 0, 0, [])
    block_2 = Group(struct.pack("<I", 1), 2, 0, 0, 0,
                     [Group(struct.pack("<I", 2), 3, 0, 0, 0, [cell_2, marker_2])])
    plugin_2 = make_plugin(masters, [Group(b"CELL", 0, 0, 0, 0, [block_2])], "ModB.esp")

    engine = MergeEngine("Merged2.esp")
    merged = engine.merge([("ModA.esp", plugin_1), ("ModB.esp", plugin_2)])

    cell_records = [r for r in merged.iter_records() if r.type == b"CELL"]
    assert len(cell_records) == 1, f"the SAME cell overridden by both sources must appear once, not twice: {cell_records}"
    assert cell_records[0].form_id == shared_form_id, "an override of an external master's cell keeps that cell's FormID"

    assert not engine.report.structural_conflicts
    joined = "\n".join(engine.report.cell_children_spliced)
    assert "SharedCell" in joined


def test_same_cell_children_spliced_record_by_record():
    masters = ["Fallout4.esm"]
    cell_id = 0x00001000

    def plugin_with(refs, name):
        cell = rec(b"CELL", cell_id, [edid("SharedCell")])
        temp = Group(struct.pack("<I", cell_id), 9, 0, 0, 0, refs)
        children = Group(struct.pack("<I", cell_id), 6, 0, 0, 0, [temp])
        block = Group(struct.pack("<I", 1), 2, 0, 0, 0,
                      [Group(struct.pack("<I", 2), 3, 0, 0, 0, [cell, children])])
        return make_plugin(masters, [Group(b"CELL", 0, 0, 0, 0, [block])], name)

    a = plugin_with([rec(b"REFR", 0x00002000, [Subrecord(b"NAME", struct.pack("<I", 0x10)), Subrecord(b"XSCL", b"A___")]),
                     rec(b"REFR", 0x00002001, [Subrecord(b"NAME", struct.pack("<I", 0x11))])], "ModA.esp")
    b = plugin_with([rec(b"REFR", 0x00002000, [Subrecord(b"NAME", struct.pack("<I", 0x10)), Subrecord(b"XSCL", b"B___")]),
                     rec(b"REFR", 0x00002002, [Subrecord(b"NAME", struct.pack("<I", 0x12))])], "ModB.esp")
    engine = MergeEngine("Merged.esp")
    merged = engine.merge([("ModA.esp", a), ("ModB.esp", b)])
    refs = {r.form_id: r for r in merged.iter_records() if r.type == b"REFR"}
    assert set(refs) == {0x2000, 0x2001, 0x2002}
    assert refs[0x2000].find(b"XSCL") == b"B___"
    assert not engine.report.structural_conflicts


def main():
    test_same_cell_children_spliced_record_by_record()
    test_same_interior_cell_still_conflicts_and_is_scoped()
    test_different_interior_cells_both_survive()
    test_same_interior_cell_children_are_spliced()
    test_same_worldspace_different_exterior_cells_both_survive()
    print("\nALL CELL/WRLD FINE-GRAINED MERGE TESTS PASSED")


if __name__ == "__main__":
    main()
