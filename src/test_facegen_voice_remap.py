import sys

sys.path.insert(0, ".")

import json
import os
import struct
import tempfile

from mergenasty import nif
from mergenasty.assets import PluginPathRemapper, merge_assets
from mergenasty.esp import renamemap
from mergenasty.esp.binary import Group, Plugin, Record, Subrecord, load_plugin, save_plugin
from mergenasty.esp.formid import OwnRecordAllocator
from mergenasty.esp.merge import MergeEngine


def _short(s: bytes) -> bytes:
    return bytes([len(s) + 1]) + s + b"\x00"


def _sized(s: str) -> bytes:
    b = s.encode("latin-1")
    return struct.pack("<I", len(b)) + b


def make_nif(texture_sets, other_block=b"\x11" * 13):
    types = ["NiNode", "BSShaderTextureSet"]
    blocks = [(0, other_block)]
    for paths in texture_sets:
        blocks.append((1, struct.pack("<i", len(paths)) + b"".join(_sized(p) for p in paths)))
    out = bytearray(b"Gamebryo File Format, Version 20.2.0.7\n")
    out += struct.pack("<IBII", 0x14020007, 1, 12, len(blocks))
    out += struct.pack("<I", 130)
    out += _short(b"kcissicknasty") + _short(b"") + _short(b"") + _short(b"")
    out += struct.pack("<H", len(types)) + b"".join(_sized(t) for t in types)
    out += struct.pack(f"<{len(blocks)}H", *[t for t, _ in blocks])
    out += struct.pack(f"<{len(blocks)}I", *[len(b) for _, b in blocks])
    out += struct.pack("<II", 1, 4) + _sized("Face")
    out += struct.pack("<I", 0)
    for _, b in blocks:
        out += b
    out += struct.pack("<II", 1, 0)
    return bytes(out)


TINTS = [
    "Data\\Textures\\Actors\\Character\\FaceCustomization\\ModA.esp\\00000801_d.dds",
    "Data\\Textures\\Actors\\Character\\FaceCustomization\\ModA.esp\\00000801_msn.dds",
    "Data\\Textures\\Actors\\Character\\FaceCustomization\\ModA.esp\\00000801_s.dds",
]


def test_nif_texture_paths_rewritten_and_sizes_updated():
    data = make_nif([TINTS, ["Effects/MeatTile01_d.dds"]])
    assert nif.texture_paths(data)[:3] == TINTS
    remap = PluginPathRemapper({"ModA.esp": {0x801: 0xA22}}, "Merged.esp")
    new, n = nif.rewrite_texture_paths(data, remap.remap_texture_path)
    assert n == 3
    paths = nif.texture_paths(new)
    assert paths[0] == "Data\\Textures\\Actors\\Character\\FaceCustomization\\Merged.esp\\00000A22_d.dds"
    assert paths[3] == "Effects/MeatTile01_d.dds"
    layout = nif.parse_layout(new)
    assert layout.footer_offset + 8 == len(new)
    assert new[layout.data_start:layout.data_start + 13] == b"\x11" * 13
    print("OK: NIF tint paths rewritten, block sizes updated, other blocks untouched")


def test_nif_untouched_when_nothing_matches():
    data = make_nif([["Effects/MeatTile01_d.dds"]])
    remap = PluginPathRemapper({"ModA.esp": {0x801: 0xA22}}, "Merged.esp")
    new, n = nif.rewrite_texture_paths(data, remap.remap_texture_path)
    assert n == 0 and new is data
    print("OK: NIF with no merged-plugin tint paths is returned as-is")


def test_bad_nif_raises():
    try:
        nif.parse_layout(b"not a nif at all")
    except nif.NifError:
        print("OK: non-NIF data raises NifError")
        return
    raise AssertionError("expected NifError")


def test_path_remapper_cases():
    r = PluginPathRemapper({"ModA.esp": {0x801: 0xA22, 0x4B134: 0x4B134}, "Lamp.esl": {0x900: 0xB00}}, "Merged.esp")
    assert r.remap("meshes\\actors\\character\\facegendata\\facegeom\\ModA.esp\\00000801.nif") == \
        ("meshes\\actors\\character\\facegendata\\facegeom\\Merged.esp\\00000A22.nif", "facegeom", True)
    assert r.remap("Textures\\Actors\\Character\\FaceCustomization\\moda.esp\\00000801_msn.dds")[0] == \
        "Textures\\Actors\\Character\\FaceCustomization\\Merged.esp\\00000A22_msn.dds"
    assert r.remap("Sound\\Voice\\ModA.esp\\MaleBoston\\00000801_1.fuz")[0] == \
        "Sound\\Voice\\Merged.esp\\MaleBoston\\00000A22_1.fuz"
    assert r.remap("sound\\voice\\moda.esp\\npcmvoice\\0004b134_1.wav")[0] == \
        "sound\\voice\\Merged.esp\\npcmvoice\\0004b134_1.wav"
    assert r.remap("Sound\\Voice\\Lamp.esp\\X\\00000900_1.xwm")[0] == "Sound\\Voice\\Merged.esp\\X\\00000B00_1.xwm"
    assert r.remap("Sound\\Voice\\Fallout4.esm\\X\\00000801_1.fuz") == ("Sound\\Voice\\Fallout4.esm\\X\\00000801_1.fuz", None, False)
    assert r.remap("Meshes\\Weapons\\ModA.esp\\00000801.nif")[1] is None
    assert r.remap("Sound\\Voice\\ModA.esp\\X\\00000999_1.fuz") == ("Sound\\Voice\\Merged.esp\\X\\00000999_1.fuz", "voice", False)
    print("OK: FaceGeom/FaceCustomization/Voice paths remapped; masters and other paths left alone")


def test_merge_assets_moves_and_patches_facegen():
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "ModA")
        files = {
            "Meshes\\Actors\\Character\\FaceGenData\\FaceGeom\\ModA.esp\\00000801.nif": make_nif([TINTS]),
            "Textures\\Actors\\Character\\FaceCustomization\\ModA.esp\\00000801_d.dds": b"DDS tint",
            "Sound\\Voice\\ModA.esp\\MaleBoston\\00000802_1.fuz": b"voice",
            "Sound\\Voice\\Fallout4.esm\\MaleBoston\\00012345_1.fuz": b"vanilla override voice",
        }
        for rel, data in files.items():
            full = os.path.join(src, *rel.split("\\"))
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as fh:
                fh.write(data)
        with open(os.path.join(src, "ModA.esp"), "wb") as fh:
            fh.write(b"")
        remap = PluginPathRemapper({"ModA.esp": {0x801: 0xA22, 0x802: 0xA23}}, "Merged.esp")
        _ba2, loose, report = merge_assets([src], "Merged", fix_cubemaps=False, plugin_path_remapper=remap)
        keys = {k.lower(): k for k in loose}
        nif_key = keys["meshes\\actors\\character\\facegendata\\facegeom\\merged.esp\\00000a22.nif"]
        assert "textures\\actors\\character\\facecustomization\\merged.esp\\00000a22_d.dds" in keys
        assert "sound\\voice\\merged.esp\\maleboston\\00000a23_1.fuz" in keys
        assert "sound\\voice\\fallout4.esm\\maleboston\\00012345_1.fuz" in keys
        assert not any("moda.esp" in k for k in keys)
        assert "Merged.esp\\00000A22_d.dds" in nif.texture_paths(loose[nif_key])[0]
        assert report.voice_remapped == 1 and report.facegen_nif_paths_rewritten == 3
        assert not report.plugin_path_unmatched and not report.nif_rewrite_errors
    print("OK: merge_assets moves FaceGen/voice into the merged plugin's folders and patches the NIF")


def _make_header(masters):
    subs = [Subrecord(b"HEDR", struct.pack("<fII", 1.0, 10, 0x800)), Subrecord(b"CNAM", b"kcissicknasty\x00")]
    for m in masters:
        subs.append(Subrecord(b"MAST", m.encode() + b"\x00"))
        subs.append(Subrecord(b"DATA", struct.pack("<Q", 0)))
    return Record(b"TES4", 0x1, 0, 0, 0, 0, subs)


def _plugin(masters, recs, filename):
    p = Plugin(header=_make_header(masters), masters=masters,
               top_groups=[Group(b"MISC", 0, 0, 0, 0, recs)], filename=filename)
    return load_plugin(save_plugin(p), filename=filename)


def _misc(fid, name):
    return Record(b"MISC", 0, fid, 0, 44, 0, [Subrecord(b"EDID", name.encode() + b"\x00")])


def test_zmerge_map_preload_keeps_listed_and_unlisted_ids():
    a = _plugin(["Fallout4.esm"], [_misc(0x01000800, "A800"), _misc(0x01000801, "A801")], "ModA.esp")
    b = _plugin(["Fallout4.esm"], [_misc(0x01000800, "B800"), _misc(0x01000805, "B805")], "ModB.esl")
    prev = _plugin(["Fallout4.esm"], [_misc(0x01000800, "A800"), _misc(0x01000801, "A801"),
                                       _misc(0x01000900, "B800"), _misc(0x01000805, "B805"),
                                       _misc(0x01000950, "RemovedModRecord")], "Merged.esp")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "map.json")
        with open(path, "w") as fh:
            json.dump({"ModA.esp": {}, "ModB.esp": {"000800": "000900"}, "Gone.esp": {}}, fh)
        assert renamemap.is_zmerge_map(path)
        preload, stats = renamemap.load_zmerge_map(path, [("ModA.esp", a), ("ModB.esl", b)], prev)
    assert stats["renumbered"] == 1 and stats["kept"] == 3
    assert stats["unmatched_sources"] == ["Gone.esp"]
    assert stats["reserved_from_previous"] == 1
    c = _plugin(["Fallout4.esm"], [_misc(0x01000800, "C800")], "ModC.esp")
    engine = MergeEngine("Merged.esp", rename_map_preload=preload)
    merged = engine.merge([("ModA.esp", a), ("ModB.esl", b), ("ModC.esp", c)])
    ids = {r.find(b"EDID").rstrip(b"\x00").decode(): r.form_id & 0xFFFFFF for r in merged.iter_records()}
    assert ids["A800"] == 0x800 and ids["A801"] == 0x801
    assert ids["B800"] == 0x900 and ids["B805"] == 0x805
    assert ids["C800"] > 0x950
    print("OK: zMerge map preload keeps renumbered + unlisted IDs, reserves removed records, new records go above")


def test_zmerge_preload_rematches_by_editor_id():
    a = _plugin(["Fallout4.esm"], [_misc(0x01000005, "Moved"), _misc(0x01000006, "Brand New")], "ModA.esp")
    prev = _plugin(["Fallout4.esm"], [_misc(0x01000900, "Moved"), _misc(0x01000005, "SomethingElse")], "Merged.esp")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "map.json")
        with open(path, "w") as fh:
            json.dump({"ModA.esp": {}}, fh)
        preload, stats = renamemap.load_zmerge_map(path, [("ModA.esp", a)], prev)
    assert preload[("moda.esp", 0x005)] == 0x900
    assert ("moda.esp", 0x006) not in preload
    assert len(stats["edid_corrected"]) == 1 and stats["no_previous_match"] == 1
    engine = MergeEngine("Merged.esp", rename_map_preload=preload)
    merged = engine.merge([("ModA.esp", a)])
    ids = {r.find(b"EDID").rstrip(b"\x00").decode(): r.form_id & 0xFFFFFF for r in merged.iter_records()}
    assert ids["Moved"] == 0x900 and ids["Brand New"] not in (0x900, 0x005)
    print("OK: a record whose local ID changed upstream is re-matched to its old FormID by EditorID")


def test_rename_map_format_not_mistaken_for_zmerge():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "x_rename_map.json")
        with open(path, "w") as fh:
            json.dump(renamemap.build_rename_map(OwnRecordAllocator(), "x.esp", []), fh)
        assert not renamemap.is_zmerge_map(path)
    print("OK: MERGEnasty's own rename-map format is not treated as a zMerge map")


def test_orphan_facegen_voice_dropped_when_asked():
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "ModA")
        files = {
            "Sound\\Voice\\ModA.esp\\MaleBoston\\00000802_1.fuz": b"kept",
            "Sound\\Voice\\ModA.esp\\MaleBoston\\00000999_1.fuz": b"orphan",
        }
        for rel, data in files.items():
            full = os.path.join(src, *rel.split("\\"))
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as fh:
                fh.write(data)
        remap = PluginPathRemapper({"ModA.esp": {0x802: 0xA23}}, "Merged.esp", drop_orphans=True)
        _ba2, loose, report = merge_assets([src], "Merged", fix_cubemaps=False, plugin_path_remapper=remap)
        keys = {k.lower() for k in loose}
        assert keys == {"sound\\voice\\merged.esp\\maleboston\\00000a23_1.fuz"}, keys
        assert len(report.plugin_path_dropped) == 1 and not report.plugin_path_unmatched
    print("OK: orphan FaceGen/voice files are left out when drop_orphans is on")


def test_drop_masters():
    a = _plugin(["Fallout4.esm", "DLCRobot.esm"], [_misc(0x02000800, "A800")], "ModA.esp")
    engine = MergeEngine("Merged.esp", drop_masters=["DLCRobot.esm"])
    merged = engine.merge([("ModA.esp", a)])
    assert [m.lower() for m in merged.masters] == ["fallout4.esm"]
    assert not engine.report.possible_stale_refs
    kw = Record(b"MISC", 0, 0x02000801, 0, 44, 0, [Subrecord(b"EDID", b"B\x00"),
                Subrecord(b"KSIZ", struct.pack("<I", 1)), Subrecord(b"KWDA", struct.pack("<I", 0x01000F99))])
    b = _plugin(["Fallout4.esm", "DLCRobot.esm"], [kw], "ModB.esp")
    engine = MergeEngine("Merged.esp", drop_masters=["DLCRobot.esm"])
    engine.merge([("ModB.esp", b)])
    assert any("dlcrobot.esm" in x.lower() for x in engine.report.possible_stale_refs)
    print("OK: drop_masters removes an unreferenced master and reports a referenced one")


if __name__ == "__main__":
    test_nif_texture_paths_rewritten_and_sizes_updated()
    test_nif_untouched_when_nothing_matches()
    test_bad_nif_raises()
    test_path_remapper_cases()
    test_merge_assets_moves_and_patches_facegen()
    test_zmerge_map_preload_keeps_listed_and_unlisted_ids()
    test_zmerge_preload_rematches_by_editor_id()
    test_rename_map_format_not_mistaken_for_zmerge()
    test_orphan_facegen_voice_dropped_when_asked()
    test_drop_masters()
    print("\nALL FACEGEN / VOICE / ZMERGE-MAP TESTS PASSED")
