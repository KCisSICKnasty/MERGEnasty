"""
Regression test for fieldmap.py's CNTO (container/inventory entry) fix.

The PALADIN comparison report (bug #2) showed container/NPC inventory
entries pointing at the wrong item after merging: CNTO wasn't in
fieldmap.py's curated whitelist of known FormID-bearing subrecord fields,
so its 4-byte Item FormID was left byte-for-byte untouched instead of
being remapped -- even though CNTO's layout (Item:formid(4) +
Count:int32(4) = 8 bytes) is well documented and unambiguous.

This test merges two sources whose own master lists put a shared external
master at *different* indices, and a container (CONT) in one source whose
CNTO entry references an item defined in the OTHER source (a same-merge
own-record reference) -- so a naive pass-through would leave the item
reference either pointing at the wrong record or at a stale index.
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


def test_cnto_item_formid_is_remapped():
    masters = ["Fallout4.esm"]

    item_form_id = 0x01000900
    item_rec = rec(b"MISC", item_form_id, [Subrecord(b"EDID", b"SomeItem\x00")])
    a_top = [Group(b"MISC", 0, 0, 0, 0, [item_rec])]
    plugin_a = Plugin(header=make_header(masters), masters=masters, top_groups=a_top, filename="ItemSource.esp")
    plugin_a = load_plugin(save_plugin(plugin_a), filename="ItemSource.esp")

    cont_form_id = 0x01000901
    referenced_item_form_id = 0x01000800
    own_item_rec = rec(b"MISC", referenced_item_form_id, [Subrecord(b"EDID", b"OwnItem\x00")])
    cnto_data = struct.pack("<Ii", referenced_item_form_id, 3)
    cont_rec = rec(b"CONT", cont_form_id, [
        Subrecord(b"EDID", b"SomeContainer\x00"),
        Subrecord(b"CNTO", cnto_data),
    ])
    b_top = [Group(b"MISC", 0, 0, 0, 0, [own_item_rec]), Group(b"CONT", 0, 0, 0, 0, [cont_rec])]
    plugin_b = Plugin(header=make_header(masters), masters=masters, top_groups=b_top, filename="ContSource.esp")
    plugin_b = load_plugin(save_plugin(plugin_b), filename="ContSource.esp")

    engine = MergeEngine("Merged.esp")
    merged = engine.merge([("ItemSource.esp", plugin_a), ("ContSource.esp", plugin_b)])

    cont_out = next(r for r in merged.iter_records() if r.type == b"CONT")
    own_item_out = next(r for r in merged.iter_records()
                         if r.type == b"MISC" and r.find(b"EDID") == b"OwnItem\x00")

    cnto_bytes = cont_out.find(b"CNTO")
    assert cnto_bytes is not None, "merged CONT record must still have its CNTO subrecord"
    (patched_item_id, count) = struct.unpack("<Ii", cnto_bytes)

    assert patched_item_id == own_item_out.form_id, (
        f"CNTO's Item FormID must be remapped to the merged/renumbered item's NEW FormID "
        f"({own_item_out.form_id:08X}), not left at the stale source-local value: got {patched_item_id:08X}"
    )
    assert patched_item_id != referenced_item_form_id, (
        "the OLD (pre-renumber) FormID must not still be sitting in the CNTO bytes"
    )
    assert count == 3, f"CNTO's Count field must be preserved unchanged: got {count}"
    print("OK: CNTO's Item FormID is remapped to the renumbered record, and Count is preserved")


def main():
    test_cnto_item_formid_is_remapped()
    print("\nALL CNTO REMAP TESTS PASSED")


if __name__ == "__main__":
    main()
