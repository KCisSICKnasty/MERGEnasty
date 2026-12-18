"""
Regression test for a self-review finding: the merge engine identifies each
source's own new records by that source's plugin FILENAME (the only identity
a MAST cross-reference between two merged sources can use). If two DIFFERENT
mod folders happen to have their plugin literally named the same thing --
"patch.esp" is a common generic name -- the engine can't tell their own
records apart, and confirmed by direct test: one source's new records
silently vanish (overwritten as if they were the same record as the other
source's), with no warning at all. That's a real, silent violation of
"nothing may be left out."

The fix in main.run_merge() is a loud upfront refusal rather than a deeper
identity-model rework: two source folders whose plugin filenames collide
(case-insensitively) are rejected with a clear message telling the user to
rename one of them, before any merge work happens.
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
        weap = rec(b"WEAP", 0x01000800, [Subrecord(b"EDID", b"ModX_Weapon\x00")])
        armo = rec(b"ARMO", 0x01000800, [Subrecord(b"EDID", b"ModY_Armor\x00")])

        plugin_x = Plugin(header=make_header(masters), masters=masters,
                           top_groups=[Group(b"WEAP", 0, 0, 0, 0, [weap])], filename="Patch.esp")
        plugin_y = Plugin(header=make_header(masters), masters=masters,
                           top_groups=[Group(b"ARMO", 0, 0, 0, 0, [armo])], filename="patch.esp")

        fx = os.path.join(tmp, "ModX")
        fy = os.path.join(tmp, "ModY")
        os.makedirs(fx)
        os.makedirs(fy)
        with open(os.path.join(fx, "Patch.esp"), "wb") as f:
            f.write(save_plugin(plugin_x))
        with open(os.path.join(fy, "patch.esp"), "wb") as f:
            f.write(save_plugin(plugin_y))
        out = os.path.join(tmp, "out")

        result = mn.run_merge([fx, fy], "Merged", out, ask_esl=lambda r: True)
        assert not result.ok, "must refuse two source plugins with colliding filenames (case-insensitive)"
        assert "patch.esp" in result.error.lower()
        assert fx in result.error and fy in result.error, "error must name both conflicting folders"
        print("OK: duplicate-filename guard refuses case-insensitively and names both folders")

        fx2 = os.path.join(tmp, "ModX2")
        fy2 = os.path.join(tmp, "ModY2")
        os.makedirs(fx2)
        os.makedirs(fy2)
        plugin_x2 = Plugin(header=make_header(masters), masters=masters,
                            top_groups=[Group(b"WEAP", 0, 0, 0, 0, [weap])], filename="ModX.esp")
        plugin_y2 = Plugin(header=make_header(masters), masters=masters,
                            top_groups=[Group(b"ARMO", 0, 0, 0, 0, [armo])], filename="ModY.esp")
        with open(os.path.join(fx2, "ModX.esp"), "wb") as f:
            f.write(save_plugin(plugin_x2))
        with open(os.path.join(fy2, "ModY.esp"), "wb") as f:
            f.write(save_plugin(plugin_y2))
        out2 = os.path.join(tmp, "out2")
        result2 = mn.run_merge([fx2, fy2], "Merged2", out2, ask_esl=lambda r: True)
        assert result2.ok, f"normal distinct-filename merge must still succeed, got error: {result2.error}"
        all_recs = list(__import__("mergenasty.esp.binary", fromlist=["load_plugin"]).load_plugin(
            open(result2.plugin_path, "rb").read(), filename="Merged2.esp"
        ).iter_records())
        assert len(all_recs) == 2, f"both sources' distinct records must survive, got {len(all_recs)}"
        print("OK: normal merge with distinct filenames is unaffected and keeps both records")

        print("\nALL DUPLICATE-SOURCE-NAME TESTS PASSED")
    finally:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
