"""
Regression tests for VMAD Struct (type 7) and Array-of-Struct (type 17)
script property FormID remapping (bug 1b in the PALADIN comparison run 2
report: fieldmap.py's _vmad_value_size returned None for these types, so
any FormID embedded inside a struct-typed script property's members --
e.g. a quest script's struct property holding an Object reference -- was
never remapped, leaving self-references stale after a merge).

The nested-struct byte layout (member count, then that many recursively-
parsed name+type+status+value entries -- no extra header) was verified
against Mutagen's actual Fallout4 binary-translation source
(AVirtualMachineAdapter.cs's FillProperties/GetScriptEntryStruct) -- see
fieldmap._parse_and_fix_property's docstring for why a second independent
source wasn't available for this specific corner of the format, and why
Variable (type 6) / Array-of-Variable (type 16) are deliberately still
left unhandled (Mutagen itself doesn't implement them either).
"""
import struct
import sys

sys.path.insert(0, ".")

from mergenasty.esp.fieldmap import fix_vmad_scripts, fix_record


def _prop_header(name: bytes, prop_type: int, status: int = 1) -> bytes:
    return struct.pack("<H", len(name)) + name + bytes([prop_type, status])


def _object_prop(name: bytes, formid: int) -> bytes:
    return _prop_header(name, 1) + struct.pack("<Hh", 0, -1) + struct.pack("<I", formid)


def _string_prop(name: bytes, value: bytes) -> bytes:
    return _prop_header(name, 2) + struct.pack("<H", len(value)) + value


def _struct_prop(name: bytes, members: bytes, member_count: int) -> bytes:
    return _prop_header(name, 7) + struct.pack("<I", member_count) + members


def _array_of_struct_prop(name: bytes, structs) -> bytes:
    """structs: list of (member_count, members_bytes)."""
    out = _prop_header(name, 17) + struct.pack("<I", len(structs))
    for member_count, members in structs:
        out += struct.pack("<I", member_count) + members
    return out


def _variable_prop(name: bytes) -> bytes:
    return _prop_header(name, 6) + b"\x00\x00\x00\x00"


def _vmad_with_one_script(properties: bytes, prop_count: int, obj_format: int = 2) -> bytes:
    vmad = struct.pack("<hh", 6, obj_format)
    vmad += struct.pack("<h", 1)
    script_name = b"StructPropsScript"
    vmad += struct.pack("<H", len(script_name)) + script_name
    vmad += bytes([1])
    vmad += struct.pack("<H", prop_count)
    vmad += properties
    return vmad


def test_struct_property_object_member_remapped():
    original = 0x01000900
    remapped = 0x02000123

    def remap(form_id):
        assert form_id == original
        return remapped

    members = _object_prop(b"Target", original)
    struct_prop = _struct_prop(b"MyStruct", members, member_count=1)
    vmad = _vmad_with_one_script(struct_prop, prop_count=1)

    new_bytes, trailing_start = fix_vmad_scripts(vmad, remap)
    assert trailing_start == len(vmad), "a Struct property must fully parse -- no opaque trailing bytes"
    assert len(new_bytes) == len(vmad), "output length must be unchanged"
    assert struct.pack("<I", remapped) in new_bytes
    assert struct.pack("<I", original) not in new_bytes
    print("OK: a FormID inside a Struct property's Object member is remapped")


def test_array_of_struct_multiple_entries_all_remapped():
    formid_a, new_a = 0x01000900, 0x02000100
    formid_b, new_b = 0x01000901, 0x02000101
    table = {formid_a: new_a, formid_b: new_b}

    def remap(form_id):
        return table[form_id]

    members_a = _object_prop(b"Target", formid_a)
    members_b = _string_prop(b"Label", b"hi") + _object_prop(b"Target", formid_b)
    array_prop = _array_of_struct_prop(b"MyArray", [(1, members_a), (2, members_b)])
    vmad = _vmad_with_one_script(array_prop, prop_count=1)

    new_bytes, trailing_start = fix_vmad_scripts(vmad, remap)
    assert trailing_start == len(vmad), "an Array-of-Struct property must fully parse -- no opaque trailing bytes"
    assert struct.pack("<I", new_a) in new_bytes
    assert struct.pack("<I", new_b) in new_bytes
    assert struct.pack("<I", formid_a) not in new_bytes
    assert struct.pack("<I", formid_b) not in new_bytes
    print("OK: every struct entry in an Array-of-Struct property has its FormIDs remapped")


def test_nested_struct_within_struct_remapped():
    original = 0x01000900
    remapped = 0x02000123

    def remap(form_id):
        assert form_id == original
        return remapped

    inner_members = _object_prop(b"InnerTarget", original)
    inner_struct = _struct_prop(b"Inner", inner_members, member_count=1)
    outer_struct = _struct_prop(b"Outer", inner_struct, member_count=1)
    vmad = _vmad_with_one_script(outer_struct, prop_count=1)

    new_bytes, trailing_start = fix_vmad_scripts(vmad, remap)
    assert trailing_start == len(vmad), "a Struct nested inside another Struct must fully parse"
    assert struct.pack("<I", remapped) in new_bytes
    assert struct.pack("<I", original) not in new_bytes
    print("OK: a FormID nested two Struct levels deep is still found and remapped")


def test_variable_property_still_safely_bails():
    var_prop = _variable_prop(b"Unknown")
    trailing_prop = _object_prop(b"NeverReached", 0x01000900)
    vmad = _vmad_with_one_script(var_prop + trailing_prop, prop_count=2)

    def remap(form_id):
        raise AssertionError("remap() must never be called past an unparseable Variable property")

    new_bytes, trailing_start = fix_vmad_scripts(vmad, remap)
    assert trailing_start < len(vmad), "a Variable-type property must still bail out, not be silently accepted"
    assert new_bytes[trailing_start:] == vmad[trailing_start:]
    print("OK: Variable-type properties (still unverified, like Mutagen itself) safely bail rather than guess")


def test_bail_is_actually_flagged_as_not_understood():
    """Self-review finding while writing these tests: the pre-existing
    "understood length" formula on the bail path always collapsed to
    len(data) regardless of where the bail actually happened (see
    fix_vmad_scripts' comment), so fix_record() never actually reported
    understood=False for a genuinely unparseable Variable property -- it
    always claimed full understanding. This verifies the fix: a real bail
    must make fix_record() report understood=False, and a fully-parsed
    Struct property (no bail) must still report understood=True."""
    var_prop = _variable_prop(b"Unknown")
    vmad_with_bail = _vmad_with_one_script(var_prop, prop_count=1)
    _, understood = fix_record(b"QUST", b"VMAD", vmad_with_bail, lambda f: f)
    assert understood is False, (
        "a Variable-type property must make fix_record() report understood=False, not silently claim success"
    )

    struct_prop = _struct_prop(b"MyStruct", _object_prop(b"Target", 0x01000900), member_count=1)
    vmad_ok = _vmad_with_one_script(struct_prop, prop_count=1)
    _, understood_ok = fix_record(b"QUST", b"VMAD", vmad_ok, lambda f: f)
    assert understood_ok is True, "a fully-parsed Struct property (no fragment trailer) must report understood=True"
    print("OK: a genuine bail is correctly reported as understood=False (was silently True before this fix)")


def main():
    test_struct_property_object_member_remapped()
    test_array_of_struct_multiple_entries_all_remapped()
    test_nested_struct_within_struct_remapped()
    test_variable_property_still_safely_bails()
    test_bail_is_actually_flagged_as_not_understood()
    print("\nALL VMAD STRUCT/ARRAY-OF-STRUCT PROPERTY TESTS PASSED")


if __name__ == "__main__":
    main()
