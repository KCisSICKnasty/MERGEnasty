"""
Regression test for MergeEngine._fix_preserved_base_index: when the base
plugin's self index moves, the raw byte scan must leave fully parsed fields
alone. A CELL XCRI holds mesh hashes and (reference, mesh index) pairs; an
unaligned 4-byte window across a pair can look like a base FormID, and the
scan used to rewrite the low byte of the next reference (SERVO 2026-10-18,
Fort Hagen Command Center).
"""
import sys

sys.path.insert(0, ".")

import struct
from types import SimpleNamespace

from mergenasty.esp.binary import Group, Record, Subrecord
from mergenasty.esp.merge import MergeEngine


class _Lookup:
    def get_owning_plugin(self, name):
        return SimpleNamespace(masters=["Fallout4.esm"], iter_records=lambda: [])


def _engine(old, new_masters, locals_):
    e = SimpleNamespace()
    e._preserve_base_self_idx = old
    e._preserve_base_norm = "servo.esp"
    e._preserved_base_locals = set(locals_)
    e.master_table = SimpleNamespace(masters=new_masters)
    e.master_lookup = _Lookup()
    e._STRING_CODES = MergeEngine._STRING_CODES
    e.report = SimpleNamespace(structural_conflicts=[])
    return e


def test_xcri_untouched():
    ref = 0x00099907
    mesh_index = 0x00000005
    xcri = struct.pack("<II", 1, 4) + struct.pack("<I", 0xDEADBEEF) + struct.pack("<IIII", 0x00012345, mesh_index, ref, 0)
    cell = Record(b"CELL", 0, 0x0000CD2A, 0, 131, 0, [Subrecord(b"XCRI", xcri)])
    masters = ["Fallout4.esm", "DLCRobot.esm", "DLCworkshop01.esm", "DLCCoast.esm", "DLCworkshop02.esm",
               "DLCworkshop03.esm", "DLCNukaWorld.esm", "ccA.esl", "ccB.esl"]
    eng = _engine(7, masters, [0x000005])
    g = Group(b"CELL", 0, 0, 0, 0, [cell])
    MergeEngine._fix_preserved_base_index(eng, [g])
    assert g.children[0].find(b"XCRI") == xcri, "XCRI bytes changed"


def test_unparsed_still_fixed():
    blob = b"\x01" + struct.pack("<I", 0x07000005) + b"\x02"
    rec = Record(b"MISC", 0, 0x09000010, 0, 131, 0, [Subrecord(b"ZZZZ", blob)])
    masters = ["Fallout4.esm", "DLCRobot.esm", "DLCworkshop01.esm", "DLCCoast.esm", "DLCworkshop02.esm",
               "DLCworkshop03.esm", "DLCNukaWorld.esm", "ccA.esl", "ccB.esl"]
    eng = _engine(7, masters, [0x000005])
    g = Group(b"MISC", 0, 0, 0, 0, [rec])
    MergeEngine._fix_preserved_base_index(eng, [g])
    assert g.children[0].find(b"ZZZZ") == b"\x01" + struct.pack("<I", 0x09000005) + b"\x02", "unparsed field not fixed"


if __name__ == "__main__":
    test_xcri_untouched()
    test_unparsed_still_fixed()
    print("ALL PRESERVED-BASE XCRI TESTS PASSED")
