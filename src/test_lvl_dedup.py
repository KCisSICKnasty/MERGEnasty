"""
Regression test for a real bug found during self-review, comparing
MERGEnasty's leveled-list deep-merge against Wrye Bash's Bashed Patch
leveled-list merger (studied for design/bug research, not copied --
Wrye Bash is GPLv3, this is a from-scratch reimplementation; see the
"Smash Patch" section of the README).

The bug: _deep_merge_lvl used to sum every contributing plugin's FULL
LVLO entry list with no de-duping. That's fine when a leveled list
conflict happens because two mods add two DIFFERENT entries starting
from nothing -- but a leveled-list conflict almost always means
multiple merged mods each override the SAME base list (vanilla or a
DLC's), so every contributor's list is "the entries it inherited, plus
whatever that mod itself added/changed" -- not just that mod's own
addition. Summing all of those blindly counted every INHERITED entry
once per contributor, silently multiplying its drop chance/weight by
however many merged mods still carried it forward.

This test builds a vanilla-style LVLI with ONE original entry, then two
mods that each override it: both still carry the original entry
(as any real override naturally would) AND each adds its own, distinct,
new entry. The old code would produce 4 LVLO entries (original x2 + A's
addition + B's addition); the fix produces the correct 3 (original x1 +
both additions), by taking each distinct entry's MAX count across
contributors rather than the sum.
"""
import struct
import sys

sys.path.insert(0, ".")

from mergenasty.esp.binary import Group, Plugin, Record, Subrecord, save_plugin, load_plugin
from mergenasty.esp.merge import MergeEngine


def make_header(masters, self_new_start=0x800):
    subs = [Subrecord(b"HEDR", struct.pack("<fII", 1.0, 10, self_new_start))]
    subs.append(Subrecord(b"CNAM", b"tester\x00"))
    for m in masters:
        subs.append(Subrecord(b"MAST", m.encode() + b"\x00"))
        subs.append(Subrecord(b"DATA", struct.pack("<Q", 0)))
    return Record(b"TES4", 0, 0, 0, 0, 0, subs)


def rec(rtype, form_id, subs, flags=0):
    return Record(rtype, flags, form_id, 0, 44, 0, subs)


VANILLA_LVLI_FORMID = 0x0004270A
ORIGINAL_ENTRY_TARGET = 0x0001A332


def lvlo(target_formid: int, level: int = 1, count: int = 1) -> bytes:
    return (struct.pack("<hh", level, 0)[:2] + b"\x00\x00" +
            struct.pack("<I", target_formid) +
            struct.pack("<hh", count, 0)[:2] + b"\x00\x00")


def build_plugin(filename, own_addition_target):
    masters = ["Fallout4.esm"]
    override_lvli = rec(b"LVLI", VANILLA_LVLI_FORMID, [
        Subrecord(b"EDID", b"VanillaLvli\x00"),
        Subrecord(b"LVLD", bytes([0])),
        Subrecord(b"LVLF", bytes([0])),
        Subrecord(b"LLCT", bytes([2])),
        Subrecord(b"LVLO", lvlo(ORIGINAL_ENTRY_TARGET)),
        Subrecord(b"LVLO", lvlo(own_addition_target)),
    ])
    top = [Group(b"LVLI", 0, 0, 0, 0, [override_lvli])]
    header = make_header(masters)
    return Plugin(header=header, masters=masters, top_groups=top, filename=filename)


def main():
    a = build_plugin("PluginA.esp", own_addition_target=0x00010001)
    b = build_plugin("PluginB.esp", own_addition_target=0x00010002)
    a2 = load_plugin(save_plugin(a), filename="PluginA.esp")
    b2 = load_plugin(save_plugin(b), filename="PluginB.esp")

    engine = MergeEngine("MERGEnasty_Test.esp")
    merged = engine.merge([("PluginA.esp", a2), ("PluginB.esp", b2)])

    all_recs = []
    for grp in merged.top_groups:
        all_recs.extend(grp.children)
    lvli_candidates = [r for r in all_recs if r.type == b"LVLI"]
    assert len(lvli_candidates) == 1, f"expected exactly 1 merged LVLI record, got {len(lvli_candidates)}"
    lvli = lvli_candidates[0]

    lvlo_entries = [s.data for s in lvli.subrecords if s.code == b"LVLO"]
    assert len(lvlo_entries) == 3, (
        f"expected 3 deep-merged LVLO entries (1 shared inherited entry, not "
        f"duplicated, + 2 distinct additions), got {len(lvlo_entries)} -- "
        f"the leveled-list entry duplication bug may have regressed"
    )

    refs = [struct.unpack_from("<I", e, 4)[0] for e in lvlo_entries]
    from collections import Counter
    counts = Counter(refs)
    assert counts.get(0x00010001) == 1, f"shared/inherited entry counted {counts.get(0x00010001)} times, expected 1"

    llct = [s.data for s in lvli.subrecords if s.code == b"LLCT"][0]
    assert llct[0] == 3, f"LLCT count byte should match the deduped entry count (3), got {llct[0]}"

    assert engine.report.leveled_list_entries_deduped == 1, (
        f"expected the report to note exactly 1 avoided duplicate repetition, "
        f"got {engine.report.leveled_list_entries_deduped}"
    )

    print("OK: shared/inherited leveled-list entry counted once (not once per contributing mod)")
    print("OK: both mods' distinct additions survived")
    print("OK: report.leveled_list_entries_deduped correctly reflects the avoided duplication")
    print("\nALL LEVELED-LIST DEDUP TESTS PASSED")


if __name__ == "__main__":
    main()
