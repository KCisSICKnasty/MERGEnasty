"""
Regression tests for the two pieces of work MERGEnasty CAN safely do in
response to a request to "recompile scripts" and "take PreVis/Precombines
into account": it can't actually invoke a Papyrus compiler (needs the
.psc source most mods don't ship, plus the full import path for every
mod being merged) or the Creation Kit's precombine/previs geometry
processing (a completely different, non-binary, rendering-dependent
pipeline) -- both are explicitly out of scope, the same way CELL/WRLD
structural merging already was. What it CAN do, in the same
"detect and flag, don't guess" spirit as the ESP-side stale-reference
scan:

  1. Scan compiled .pex scripts carried through during asset merging for
     the literal bytes of an OLD FormID the merge renumbered -- catching
     the one realistic way a script silently breaks post-merge (a
     hardcoded Game.GetFormFromFile()-style literal baked into the
     bytecode at compile time; a CK-auto-filled VMAD property, the far
     more common case, is already fixed directly on the record and needs
     no recompilation at all).

  2. Note in the report whenever the merge carries CELL/WORLDSPACE
     content at all (not just the pre-existing "two sources touched the
     same cell" conflict case), pointing at the user's own established
     PJM/Creation-Kit precombine-previs check workflow.
"""
import sys

sys.path.insert(0, ".")

import os
import shutil
import struct
import tempfile

from mergenasty import assets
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


def test_pex_with_hardcoded_old_formid_is_flagged():
    masters = ["Fallout4.esm"]
    quest = rec(b"QUST", 0x01000900, [Subrecord(b"EDID", b"MyQuest\x00")])
    plugin = Plugin(header=make_header(masters), masters=masters,
                     top_groups=[Group(b"QUST", 0, 0, 0, 0, [quest])], filename="Source.esp")
    plugin = load_plugin(save_plugin(plugin), filename="Source.esp")

    engine = MergeEngine("Merged.esp")
    sources = [("Source.esp", plugin)]
    engine.merge(sources)
    rename_map = engine.fragment_rename_map(sources).get("Source.esp")
    assert rename_map, "expected the quest to have been renumbered"

    tmp = tempfile.mkdtemp()
    try:
        src = os.path.join(tmp, "ModA")
        os.makedirs(os.path.join(src, "Scripts"))
        old_full = int(next(iter(rename_map)), 16)
        pex_bytes = b"FAKEPEXHEADER..." + struct.pack("<I", old_full) + b"...tail"
        with open(os.path.join(src, "Scripts", "MyQuestScript.pex"), "wb") as f:
            f.write(pex_bytes)
        with open(os.path.join(src, "Scripts", "Unrelated.pex"), "wb") as f:
            f.write(b"FAKEPEXHEADER..." + struct.pack("<I", 0xDEADBEEF) + b"...tail")

        main_ba2, loose, report = assets.merge_assets([src], "Merged", fragment_rename_maps=[rename_map])
        assert report.scripts_possibly_stale, "expected the hardcoded old FormID to be flagged"
        joined = "\n".join(report.scripts_possibly_stale)
        assert "MyQuestScript.pex" in joined
        assert "Unrelated.pex" not in joined
        print("OK: a compiled script embedding a renumbered source's OLD FormID is flagged:", report.scripts_possibly_stale)
    finally:
        shutil.rmtree(tmp)


def test_pex_scan_ignores_non_pex_and_unmapped_bytes():
    tmp = tempfile.mkdtemp()
    try:
        src = os.path.join(tmp, "ModB")
        os.makedirs(os.path.join(src, "Scripts"))
        with open(os.path.join(src, "Scripts", "Something.psc"), "wb") as f:
            f.write(struct.pack("<I", 0x01000900))
        with open(os.path.join(src, "Scripts", "Clean.pex"), "wb") as f:
            f.write(struct.pack("<I", 0x12345678))

        rename_map = {"01000900": "01000800"}
        main_ba2, loose, report = assets.merge_assets([src], "Merged", fragment_rename_maps=[rename_map])
        assert not report.scripts_possibly_stale, f"must not flag: {report.scripts_possibly_stale}"
        print("OK: non-.pex files and unrelated bytes are never flagged")
    finally:
        shutil.rmtree(tmp)


def test_cell_worldspace_note_set_for_single_source():
    masters = ["Fallout4.esm"]
    cell = rec(b"CELL", 0x01000900, [Subrecord(b"EDID", b"MyCell\x00")])
    top = [Group(b"CELL", 0, 0, 0, 0, [cell])]
    plugin = Plugin(header=make_header(masters), masters=masters, top_groups=top, filename="Source.esp")
    plugin = load_plugin(save_plugin(plugin), filename="Source.esp")

    engine = MergeEngine("Merged.esp")
    engine.merge([("Source.esp", plugin)])
    assert engine.report.cell_worldspace_labels == ["CELL"], \
        f"expected the precombine/previs note trigger to fire even for a single, non-conflicting source: {engine.report.cell_worldspace_labels}"
    print("OK: CELL content (even from a single, non-conflicting source) sets cell_worldspace_labels")


def test_cell_worldspace_note_absent_when_no_cells_touched():
    masters = ["Fallout4.esm"]
    weap = rec(b"WEAP", 0x01000900, [Subrecord(b"EDID", b"MyWeapon\x00")])
    top = [Group(b"WEAP", 0, 0, 0, 0, [weap])]
    plugin = Plugin(header=make_header(masters), masters=masters, top_groups=top, filename="Source2.esp")
    plugin = load_plugin(save_plugin(plugin), filename="Source2.esp")

    engine = MergeEngine("Merged2.esp")
    engine.merge([("Source2.esp", plugin)])
    assert engine.report.cell_worldspace_labels == [], \
        f"a merge touching no CELL/WRLD content must not trigger the note: {engine.report.cell_worldspace_labels}"
    print("OK: a merge with no CELL/WRLD content leaves cell_worldspace_labels empty")


def main():
    test_pex_with_hardcoded_old_formid_is_flagged()
    test_pex_scan_ignores_non_pex_and_unmapped_bytes()
    test_cell_worldspace_note_set_for_single_source()
    test_cell_worldspace_note_absent_when_no_cells_touched()
    print("\nALL PEX-SCAN / PRECOMBINE-NOTE TESTS PASSED")


if __name__ == "__main__":
    main()
