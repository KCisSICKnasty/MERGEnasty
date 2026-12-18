"""
Regression test for MergeEngine._fix_preserved_base_index on subrecords with
a known xEdit layout: only the layout's FormID offsets may be rewritten when
the base plugin's self index moves. A one-byte-step scan used to match an
unaligned window inside NPC_ ACBS and change its unused trailing field
(CODEX BoS Weapons Pack merge 2026-10-25, NPC 000F61C0).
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
    e._preserve_base_norm = "codex.esp"
    e._preserved_base_locals = set(locals_)
    e.master_table = SimpleNamespace(masters=new_masters)
    e.master_lookup = _Lookup()
    e._STRING_CODES = MergeEngine._STRING_CODES
    e.report = SimpleNamespace(structural_conflicts=[])
    return e


MASTERS = ["Fallout4.esm", "DLCNukaWorld.esm"]


def test_acbs_window_untouched():
    acbs = bytes.fromhex("0000000000000100010001000000001c08000100")
    assert len(acbs) == 20 and struct.unpack_from("<I", acbs, 15)[0] == 0x0100081C
    npc = Record(b"NPC_", 0, 0x000F61C0, 0, 131, 0, [Subrecord(b"ACBS", acbs)])
    eng = _engine(1, MASTERS, [0x00081C])
    g = Group(b"NPC_", 0, 0, 0, 0, [npc])
    MergeEngine._fix_preserved_base_index(eng, [g])
    assert g.children[0].find(b"ACBS") == acbs, "ACBS bytes changed"


if __name__ == "__main__":
    test_acbs_window_untouched()
    print("ALL PRESERVED-BASE SCHEMA TESTS PASSED")
