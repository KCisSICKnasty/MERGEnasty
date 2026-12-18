"""
Regression tests for the CELL/WRLD structural-path FormID + Group-label fix.

The PALADIN comparison report (bug #4) showed a merged WRLD record still
carrying the wrong master index after merging: the structural path
(_fix_record_tree, used for CELL/WRLD trees) copied `rec.form_id` through
unchanged instead of remapping it the same way every other record's own
identity is remapped, and never touched a Group's `label` field even when
that label IS itself a FormID (World Children / Cell Children groups).

These tests reproduce the exact mechanism: two sources whose OWN master
lists put a given external master at *different* indices than where that
master ends up in the MERGED master table, so a naive pass-through would
keep a stale, now-wrong index byte.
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


def test_structural_formid_and_label_remapped():
    other_masters = ["Fallout4.esm", "DLCCoast.esm"]
    other_rec = rec(b"MISC", 0x01000900, [Subrecord(b"EDID", b"OtherMisc\x00")])
    other_top = [Group(b"MISC", 0, 0, 0, 0, [other_rec])]
    other = Plugin(header=make_header(other_masters), masters=other_masters,
                    top_groups=other_top, filename="Other.esp")
    other = load_plugin(save_plugin(other), filename="Other.esp")

    mod_masters = ["Fallout4.esm", "DLCRobot.esm"]
    wrld_form_id = (1 << 24) | 0x00290F
    wrld_rec = rec(b"WRLD", wrld_form_id, [Subrecord(b"EDID", b"SomeWorld\x00")])
    children_group = Group(struct.pack("<I", wrld_form_id), 1, 0, 0, 0, [])
    wrld_group = Group(b"WRLD", 0, 0, 0, 0, [wrld_rec, children_group])
    mod_top = [wrld_group]
    mod = Plugin(header=make_header(mod_masters), masters=mod_masters,
                 top_groups=mod_top, filename="Mod.esp")
    mod = load_plugin(save_plugin(mod), filename="Mod.esp")

    engine = MergeEngine("Merged.esp")
    merged = engine.merge([("Other.esp", other), ("Mod.esp", mod)])

    norm_masters = [m.lower() for m in merged.masters]
    assert norm_masters == ["fallout4.esm", "dlccoast.esm", "dlcrobot.esm"], (
        f"expected merged master order [Fallout4.esm, DLCCoast.esm, DLCRobot.esm], got {merged.masters}"
    )
    dlcrobot_merged_index = norm_masters.index("dlcrobot.esm")
    assert dlcrobot_merged_index == 2

    wrld_out = next(r for r in merged.iter_records() if r.type == b"WRLD")
    got_index = wrld_out.form_id >> 24
    assert got_index == dlcrobot_merged_index, (
        f"WRLD record's own FormID must be re-encoded against the MERGED master table "
        f"(index {dlcrobot_merged_index}), not left at its stale source-local index: got index {got_index} "
        f"(form_id {wrld_out.form_id:08X})"
    )

    def find_children_label(groups):
        for g in groups:
            for child in g.children:
                if isinstance(child, Group) and child.group_type == 1:
                    return child.label
                if isinstance(child, Group):
                    found = find_children_label([child])
                    if found is not None:
                        return found
        return None

    label = find_children_label(merged.top_groups)
    assert label is not None, "expected to find the World Children group in the merged output"
    (label_value,) = struct.unpack("<I", label)
    assert label_value == wrld_out.form_id, (
        f"World Children group's label must be updated to the WRLD record's NEW FormID "
        f"({wrld_out.form_id:08X}), not left stale: got {label_value:08X}"
    )
    print("OK: structural WRLD record FormID and its World-Children group label are both "
          "remapped against the merged master table, not left at stale source-local values")


def main():
    test_structural_formid_and_label_remapped()
    print("\nALL STRUCTURAL FORMID REMAP TESTS PASSED")


if __name__ == "__main__":
    main()
