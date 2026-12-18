"""
Regression test for a second self-review finding: `_find_plugin_in_folder`
(now `_find_plugins_in_folder`) only ever looked at the first plugin file,
alphabetically, inside a mod folder -- if a mod folder legitimately contains
more than one plugin (a main .esp plus an optional patch .esl, say -- not
uncommon for real mods), every plugin after the first was silently ignored
and never made it into the merge at all, with nothing in the report to say
so. That's the same category of "nothing may be left out" violation as the
duplicate-source-filename bug fixed earlier this session.

Every internal per-source table (the FormID allocator, the asset merger's
fragment-rename map) is keyed one entry per mod FOLDER, matching how
MO2/Vortex lay mods out and how zMerge/zEdit themselves scope a merge -- not
per plugin file -- so a deeper "handle N plugins per folder" rework would
touch a lot of already-tested code for comparatively rare input shape.
Consistent with the same fix already applied for colliding source filenames,
run_merge() instead refuses loudly and tells the user exactly what to do
(split the plugins into their own folders) rather than silently dropping one.
"""
import os
import shutil
import struct
import sys
import tempfile

sys.path.insert(0, ".")

from mergenasty import main as mn
from mergenasty.esp.binary import Group, Plugin, Record, Subrecord, save_plugin


def make_header(masters):
    subs = [Subrecord(b"HEDR", struct.pack("<fII", 1.0, 10, 0x800))]
    subs.append(Subrecord(b"CNAM", b"tester\x00"))
    for m in masters:
        subs.append(Subrecord(b"MAST", m.encode() + b"\x00"))
        subs.append(Subrecord(b"DATA", struct.pack("<Q", 0)))
    return Record(b"TES4", 0x1, 0, 0, 0, 0, subs)


def rec(rtype, form_id, subs):
    return Record(rtype, 0, form_id, 0, 44, 0, subs)


def main():
    tmp = tempfile.mkdtemp()
    try:
        masters = ["Fallout4.esm"]
        weap = rec(b"WEAP", 0x01000800, [Subrecord(b"EDID", b"MainWeapon\x00")])
        armo = rec(b"ARMO", 0x01000800, [Subrecord(b"EDID", b"PatchArmor\x00")])

        plugin_main = Plugin(header=make_header(masters), masters=masters,
                              top_groups=[Group(b"WEAP", 0, 0, 0, 0, [weap])], filename="Main.esp")
        plugin_patch = Plugin(header=make_header(masters), masters=masters,
                               top_groups=[Group(b"ARMO", 0, 0, 0, 0, [armo])], filename="Patch.esl")

        folder = os.path.join(tmp, "SomeMod")
        os.makedirs(folder)
        with open(os.path.join(folder, "Main.esp"), "wb") as f:
            f.write(save_plugin(plugin_main))
        with open(os.path.join(folder, "Patch.esl"), "wb") as f:
            f.write(save_plugin(plugin_patch))
        out = os.path.join(tmp, "out")

        result = mn.run_merge([folder], "Merged", out, ask_esl=lambda r: True)
        assert not result.ok, "must refuse a folder containing more than one plugin"
        assert "Main.esp" in result.error and "Patch.esl" in result.error, \
            f"error must name both plugins it found: {result.error}"
        assert folder in result.error
        print("OK: a mod folder with more than one plugin is refused, naming every plugin found")

        folder2 = os.path.join(tmp, "SomeMod2")
        os.makedirs(folder2)
        with open(os.path.join(folder2, "Main.esp"), "wb") as f:
            f.write(save_plugin(plugin_main))
        out2 = os.path.join(tmp, "out2")
        result2 = mn.run_merge([folder2], "Merged2", out2, ask_esl=lambda r: True)
        assert result2.ok, f"a normal single-plugin folder must still merge fine, got error: {result2.error}"
        print("OK: a normal single-plugin-per-folder merge is unaffected")

        print("\nALL MULTI-PLUGIN-FOLDER TESTS PASSED")
    finally:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
