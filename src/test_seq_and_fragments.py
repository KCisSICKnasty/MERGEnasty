"""
Regression tests for two gaps found by reading matortheeternal/merge-plugins'
mpMerge.pas (the predecessor to zMerge/zEdit, whose source the user pointed
Claude at) side by side with MERGEnasty:

  1. SEQ file generation (mergenasty/seq.py): Fallout 4 needs a
     Data\\seq\\<Plugin>.seq file -- a raw array of FormIDs, no header --
     listing every "Start Game Enabled" quest a plugin defines, or those
     quests can fail to start on a new game. Creation Kit generates this
     automatically at compile time; MERGEnasty didn't produce it at all
     until this fix.

  2. Script fragment files are NOT renamed: the fragment script name is
     stored as a string in the record's VMAD and the engine loads the
     script by that name, so a renumbered quest keeps finding its original
     QF_<Quest>_<OldFormID>.pex. main.py passes fragment_rename_maps=None
     to merge_assets, and these tests guard that.
"""
import os
import shutil
import struct
import sys
import tempfile

sys.path.insert(0, ".")

from mergenasty import assets, seq
from mergenasty.esp.binary import Group, Plugin, Record, Subrecord, load_plugin, save_plugin
from mergenasty.esp.merge import MergeEngine


def make_header(masters, self_new_start=0x800):
    subs = [Subrecord(b"HEDR", struct.pack("<fII", 1.0, 10, self_new_start))]
    subs.append(Subrecord(b"CNAM", b"tester\x00"))
    for m in masters:
        subs.append(Subrecord(b"MAST", m.encode() + b"\x00"))
        subs.append(Subrecord(b"DATA", struct.pack("<Q", 0)))
    return Record(b"TES4", 0x1, 0, 0, 0, 0, subs)


def rec(rtype, form_id, subs, flags=0):
    return Record(rtype, flags, form_id, 0, 44, 0, subs)


def test_seq_generation():
    masters = ["Fallout4.esm"]
    sge_qust = rec(b"QUST", 0x01000800, [
        Subrecord(b"EDID", b"MERGEnasty_SGEQuest\x00"),
        Subrecord(b"DNAM", bytes([0x01, 0, 0, 0])),
    ])
    normal_qust = rec(b"QUST", 0x01000801, [
        Subrecord(b"EDID", b"MERGEnasty_NormalQuest\x00"),
        Subrecord(b"DNAM", bytes([0x00, 0, 0, 0])),
    ])
    top = [Group(b"QUST", 0, 0, 0, 0, [sge_qust, normal_qust])]
    header = make_header(masters)
    plugin = Plugin(header=header, masters=masters, top_groups=top, filename="Test.esp")
    plugin = load_plugin(save_plugin(plugin), filename="Test.esp")

    seq_bytes = seq.build_seq_bytes(plugin)
    assert seq_bytes is not None, "expected a .seq payload -- one quest is Start Game Enabled"
    assert len(seq_bytes) == 4, f"expected exactly one FormID (4 bytes), got {len(seq_bytes)}"
    (form_id,) = struct.unpack("<I", seq_bytes)
    assert form_id == 0x01000800, f"expected the Start Game Enabled quest's FormID, got {hex(form_id)}"
    print("OK: SEQ bytes contain exactly the Start-Game-Enabled quest's FormID, raw LE u32, no header")

    top2 = [Group(b"QUST", 0, 0, 0, 0, [normal_qust])]
    plugin2 = Plugin(header=make_header(masters), masters=masters, top_groups=top2, filename="Test2.esp")
    plugin2 = load_plugin(save_plugin(plugin2), filename="Test2.esp")
    assert seq.build_seq_bytes(plugin2) is None, "no Start Game Enabled quests -- must return None, not an empty file"
    print("OK: no .seq payload produced when nothing is Start Game Enabled")


def test_fragment_files_keep_original_names():
    masters = ["Fallout4.esm"]
    quest_a = rec(b"QUST", 0x01000900, [Subrecord(b"EDID", b"QuestA\x00")])
    quest_b = rec(b"QUST", 0x01000900, [Subrecord(b"EDID", b"QuestB\x00")])

    plugin_a = Plugin(header=make_header(masters), masters=masters,
                       top_groups=[Group(b"QUST", 0, 0, 0, 0, [quest_a])], filename="PluginA.esp")
    plugin_b = Plugin(header=make_header(masters), masters=masters,
                       top_groups=[Group(b"QUST", 0, 0, 0, 0, [quest_b])], filename="PluginB.esp")
    plugin_a = load_plugin(save_plugin(plugin_a), filename="PluginA.esp")
    plugin_b = load_plugin(save_plugin(plugin_b), filename="PluginB.esp")

    engine = MergeEngine("Merged.esp")
    sources = [("PluginA.esp", plugin_a), ("PluginB.esp", plugin_b)]
    engine.merge(sources)

    rename_map = engine.fragment_rename_map(sources)
    a_map = rename_map["PluginA.esp"]
    b_map = rename_map["PluginB.esp"]
    assert a_map["01000900"] != b_map["01000900"], "A and B's renumbered FormIDs must differ"
    print("OK: fragment_rename_map gives each source's own old FormID a distinct new one:",
          a_map["01000900"], "vs", b_map["01000900"])

    main_src = open(os.path.join("mergenasty", "main.py"), encoding="utf-8").read()
    assert "fragment_rename_maps = None" in main_src, "main.py must not pass a fragment rename map to merge_assets"

    tmp = tempfile.mkdtemp()
    try:
        src_a = os.path.join(tmp, "ModA")
        src_b = os.path.join(tmp, "ModB")
        frag_dir_a = os.path.join(src_a, "Scripts", "Fragments", "Quests")
        frag_dir_b = os.path.join(src_b, "Scripts", "Fragments", "Quests")
        os.makedirs(frag_dir_a)
        os.makedirs(frag_dir_b)
        fn_a = "QF_QuestA_01000900.pex"
        fn_b = "QF_QuestB_01000900.pex"
        with open(os.path.join(frag_dir_a, fn_a), "wb") as f:
            f.write(b"\x00" * 16)
        with open(os.path.join(frag_dir_b, fn_b), "wb") as f:
            f.write(b"\x01" * 16)

        main_ba2, loose, report = assets.merge_assets([src_a, src_b], "Merged", fragment_rename_maps=None)

        loose_names = {p.rsplit("\\", 1)[-1] for p in loose}
        assert fn_a in loose_names and fn_b in loose_names, f"original fragment names must survive, got {loose_names}"
        assert not report.fragment_files_renamed
        print("OK: fragment files keep their original names:", sorted(loose_names))
    finally:
        shutil.rmtree(tmp)


def test_fragment_rename_ignores_unrelated_files():
    tmp = tempfile.mkdtemp()
    try:
        src = os.path.join(tmp, "ModA")
        os.makedirs(os.path.join(src, "Meshes"))
        with open(os.path.join(src, "Meshes", "Weapon_01000800.nif"), "wb") as f:
            f.write(b"\x00" * 8)
        os.makedirs(os.path.join(src, "Scripts", "Fragments", "Quests"))
        with open(os.path.join(src, "Scripts", "Fragments", "Quests", "QF_Other_DEADBEEF.pex"), "wb") as f:
            f.write(b"\x00" * 8)

        rename_map = {"01000800": "01000900"}
        main_ba2, loose, report = assets.merge_assets([src], "Merged",
                                                        fragment_rename_maps=[rename_map])
        names = set(loose.keys())
        assert any("Weapon_01000800.nif" in n for n in names), "non-Fragments file must be untouched"
        assert any("QF_Other_DEADBEEF.pex" in n for n in names), "fragment with an unmapped FormID must be untouched"
        assert not report.fragment_files_renamed
        print("OK: rename only ever triggers for a Fragments-folder file with a FormID this merge actually renumbered")
    finally:
        shutil.rmtree(tmp)


def main():
    test_seq_generation()
    test_fragment_files_keep_original_names()
    test_fragment_rename_ignores_unrelated_files()
    print("\nALL SEQ / FRAGMENT TESTS PASSED")


if __name__ == "__main__":
    main()
