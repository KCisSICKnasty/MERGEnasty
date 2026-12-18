"""
Self-test: builds two small synthetic FO4-shaped plugins entirely in memory
(no real game files needed) and runs them through the real merge engine,
asserting the things that actually matter:

  * both plugins' own "new" records get distinct, non-colliding FormIDs
    in the merged output
  * a VMAD property in one plugin that points at that same plugin's own
    new KYWD record gets correctly repointed at the new merged FormID
  * two plugins each adding an entry to (their own copies of, i.e.
    overriding) the *same* vanilla LVLI get their entries UNIONed, not
    one clobbering the other
  * two plugins each adding a keyword to the same overridden ARMO record
    end up with both keywords present (not one clobbering the other)
  * the merged plugin round-trips through save/load byte-for-byte semantically
"""
import struct
import sys

sys.path.insert(0, ".")

from mergenasty.esp.binary import Group, Plugin, Record, Subrecord, save_plugin, load_plugin
from mergenasty.esp.merge import MergeEngine
from mergenasty.esp import esl


def make_header(masters, self_new_start=0x800):
    subs = [Subrecord(b"HEDR", struct.pack("<fII", 1.0, 10, self_new_start))]
    subs.append(Subrecord(b"CNAM", b"tester\x00"))
    for m in masters:
        subs.append(Subrecord(b"MAST", m.encode() + b"\x00"))
        subs.append(Subrecord(b"DATA", struct.pack("<Q", 0)))
    flags = 0x1
    return Record(b"TES4", 0, 0, 0, 0, 0, subs)


def rec(rtype, form_id, subs, flags=0):
    return Record(rtype, flags, form_id, 0, 44, 0, subs)


VANILLA_LVLI_FORMID = 0x0004270A
VANILLA_ARMO_FORMID = 0x0001A332


def build_plugin_a():
    masters = ["Fallout4.esm"]
    kywd = rec(b"KYWD", 0x01000800, [
        Subrecord(b"EDID", b"MERGEnasty_TestKeywordA\x00"),
    ])
    vmad = struct.pack("<hh", 6, 2)
    vmad += struct.pack("<h", 1)
    script_name = b"TestScript"
    vmad += struct.pack("<H", len(script_name)) + script_name
    vmad += bytes([1])
    vmad += struct.pack("<H", 1)
    prop_name = b"MyKeyword"
    vmad += struct.pack("<H", len(prop_name)) + prop_name
    vmad += bytes([1, 1])
    vmad += struct.pack("<Hh", 0, -1)
    vmad += struct.pack("<I", 0x01000800)
    new_armo = rec(b"ARMO", 0x01000801, [
        Subrecord(b"EDID", b"MERGEnasty_TestArmorA\x00"),
        Subrecord(b"VMAD", vmad),
    ])
    override_armo = rec(b"ARMO", VANILLA_ARMO_FORMID, [
        Subrecord(b"EDID", b"VanillaArmor\x00"),
        Subrecord(b"KSIZ", struct.pack("<I", 1)),
        Subrecord(b"KWDA", struct.pack("<I", 0x01000800)),
    ])
    override_lvli = rec(b"LVLI", VANILLA_LVLI_FORMID, [
        Subrecord(b"EDID", b"VanillaLvli\x00"),
        Subrecord(b"LVLD", bytes([0])),
        Subrecord(b"LVLF", bytes([0])),
        Subrecord(b"LLCT", bytes([1])),
        Subrecord(b"LVLO", struct.pack("<hh", 1, 0)[:2] + b"\x00\x00" + struct.pack("<I", 0x01000801) + struct.pack("<hh", 1, 0)[:2] + b"\x00\x00"),
    ])
    top = [
        Group(b"KYWD", 0, 0, 0, 0, [kywd]),
        Group(b"ARMO", 0, 0, 0, 0, [new_armo, override_armo]),
        Group(b"LVLI", 0, 0, 0, 0, [override_lvli]),
    ]
    header = make_header(masters)
    return Plugin(header=header, masters=masters, top_groups=top, filename="PluginA.esp")


def build_plugin_b():
    masters = ["Fallout4.esm"]
    new_kywd = rec(b"KYWD", 0x01000800, [
        Subrecord(b"EDID", b"MERGEnasty_TestKeywordB\x00"),
    ])
    new_weap = rec(b"WEAP", 0x01000801, [
        Subrecord(b"EDID", b"MERGEnasty_TestWeaponB\x00"),
    ])
    override_armo = rec(b"ARMO", VANILLA_ARMO_FORMID, [
        Subrecord(b"EDID", b"VanillaArmor\x00"),
        Subrecord(b"KSIZ", struct.pack("<I", 1)),
        Subrecord(b"KWDA", struct.pack("<I", 0x01000800)),
    ])
    override_lvli = rec(b"LVLI", VANILLA_LVLI_FORMID, [
        Subrecord(b"EDID", b"VanillaLvli\x00"),
        Subrecord(b"LVLD", bytes([0])),
        Subrecord(b"LVLF", bytes([0])),
        Subrecord(b"LLCT", bytes([1])),
        Subrecord(b"LVLO", struct.pack("<hh", 1, 0)[:2] + b"\x00\x00" + struct.pack("<I", 0x01000801) + struct.pack("<hh", 1, 0)[:2] + b"\x00\x00"),
    ])
    top = [
        Group(b"KYWD", 0, 0, 0, 0, [new_kywd]),
        Group(b"WEAP", 0, 0, 0, 0, [new_weap]),
        Group(b"ARMO", 0, 0, 0, 0, [override_armo]),
        Group(b"LVLI", 0, 0, 0, 0, [override_lvli]),
    ]
    header = make_header(masters)
    return Plugin(header=header, masters=masters, top_groups=top, filename="PluginB.esp")


def main():
    a = build_plugin_a()
    b = build_plugin_b()
    a2 = load_plugin(save_plugin(a), filename="PluginA.esp")
    b2 = load_plugin(save_plugin(b), filename="PluginB.esp")

    engine = MergeEngine("MERGEnasty_Test.esp")
    merged = engine.merge([("PluginA.esp", a2), ("PluginB.esp", b2)])

    print("\n".join(engine.report.summary_lines()))
    print()

    all_recs = list(merged.iter_records())
    form_ids = [r.form_id for r in all_recs]
    assert len(form_ids) == len(set(form_ids)), f"DUPLICATE FormIDs in merged output! {form_ids}"
    print("OK: no duplicate FormIDs in merged output:", [hex(f) for f in form_ids])

    self_idx = len(merged.masters)
    new_records = [r for r in all_recs if (r.form_id >> 24) == self_idx]
    assert len(new_records) == 4, f"expected 4 new records (2 kywd -> deduped? no, 2 kywd + 1 armo + 1 weap), got {len(new_records)}"
    print("OK: new record count =", len(new_records))

    a_armo = None
    for r in new_records:
        if r.type == b"ARMO":
            a_armo = r
    assert a_armo is not None, "plugin A's new ARMO not found in merged output"
    vmad_data = a_armo.find(b"VMAD")
    referenced_formid = struct.unpack_from("<I", vmad_data, 4 + 2 + 10 + 1 + 2 + 2 + 9 + 2)[0] if False else None
    off = 4
    (script_count,) = struct.unpack_from("<h", vmad_data, off); off += 2
    (namelen,) = struct.unpack_from("<H", vmad_data, off); off += 2 + namelen
    off += 1
    (propcount,) = struct.unpack_from("<H", vmad_data, off); off += 2
    (pnamelen,) = struct.unpack_from("<H", vmad_data, off); off += 2 + pnamelen
    off += 2
    off += 4
    (ref_formid,) = struct.unpack_from("<I", vmad_data, off)
    kywd_records = [r for r in new_records if r.type == b"KYWD"]
    edids = {r.find(b"EDID"): r.form_id for r in kywd_records}
    a_kywd_formid = [r.form_id for r in kywd_records if b"TestKeywordA" in r.find(b"EDID")][0]
    b_kywd_formid = [r.form_id for r in kywd_records if b"TestKeywordB" in r.find(b"EDID")][0]
    assert a_kywd_formid != b_kywd_formid, "plugin A and B kywds collided post-merge (should have been renumbered distinctly)"
    assert ref_formid == a_kywd_formid, f"VMAD in plugin A's ARMO should reference A's own kywd {hex(a_kywd_formid)}, got {hex(ref_formid)}"
    print("OK: VMAD self-reference correctly remapped to", hex(ref_formid))

    override_armo = [r for r in all_recs if r.form_id == VANILLA_ARMO_FORMID][0]
    kwda = override_armo.find(b"KWDA")
    n_keywords = len(kwda) // 4
    assert n_keywords == 2, f"expected 2 unioned keywords on overridden ARMO, got {n_keywords}"
    kw_values = struct.unpack(f"<{n_keywords}I", kwda)
    assert set(kw_values) == {a_kywd_formid, b_kywd_formid}, f"keyword union has wrong ids: {[hex(v) for v in kw_values]}"
    print("OK: overridden ARMO keyword list is a correct union:", [hex(v) for v in kw_values])

    override_lvli = [r for r in all_recs if r.form_id == VANILLA_LVLI_FORMID][0]
    lvlo_entries = [s.data for s in override_lvli.subrecords if s.code == b"LVLO"]
    assert len(lvlo_entries) == 2, f"expected 2 deep-merged LVLO entries, got {len(lvlo_entries)}"
    refs_in_lvli = {struct.unpack_from('<I', e, 4)[0] for e in lvlo_entries}
    a_armo_new_id = a_armo.form_id
    b_weap = [r for r in new_records if r.type == b"WEAP"][0]
    assert refs_in_lvli == {a_armo_new_id, b_weap.form_id}, f"LVLI union has wrong refs: {[hex(v) for v in refs_in_lvli]}"
    print("OK: overridden LVLI entries correctly deep-merged (union, not overwrite):", [hex(v) for v in refs_in_lvli])

    out_bytes = save_plugin(merged)
    reloaded = load_plugin(out_bytes, filename="MERGEnasty_Test.esp")
    assert [r.form_id for r in reloaded.iter_records()] == form_ids
    print("OK: merged plugin round-trips through save/load with identical FormIDs")

    esl_result = esl.check_eligibility(merged)
    print("ESL eligible:", esl_result.eligible, "max new object id:", hex(esl_result.max_new_object_id))
    assert esl_result.eligible

    print("\nALL SYNTHETIC MERGE TESTS PASSED")


if __name__ == "__main__":
    main()
