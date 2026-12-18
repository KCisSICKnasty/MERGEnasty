"""
Regression test for a real bug found during self-review: fieldmap.py's
_vmad_value_size() originally keyed its property-type-to-byte-size table on
a WRONG enum (String/Int32/Float/Bool were scrambled, and a fabricated
type-8 entry existed that isn't part of the real format). The real VMAD
script-property type enum (verified against the Mutagen modding library's
Fallout4 ScriptProperty.Type, which matches the documented Skyrim VMAD
layout the two games share) is:

    0=None 1=Object 2=String 3=Int 4=Float 5=Bool 6=Variable 7=Struct
    11=ArrayOfObject 12=ArrayOfString 13=ArrayOfInt 14=ArrayOfFloat
    15=ArrayOfBool 16=ArrayOfVariable 17=ArrayOfStruct

With the wrong mapping, a script property of type String (2) would have
been treated as a fixed 4-byte value, desyncing every property parsed
after it within that script -- silently, in the cases that don't happen
to throw a struct.error/IndexError (the try/except safety net in
fix_vmad_scripts only catches the *lucky* misparses).

This test builds a single VMAD subrecord with one script that has FOUR
properties, in this order: String, Float, Bool, then Object (the Object
carries a FormID that must get correctly remapped -- if any of the three
properties before it were mis-sized, this FormID would be read from the
wrong offset and remapping would either corrupt unrelated bytes or bail
out having left the whole subrecord untouched).
"""
import struct
import sys

sys.path.insert(0, ".")

from mergenasty.esp.fieldmap import fix_vmad_scripts, _vmad_value_size


def build_vmad_with_mixed_properties(object_formid: int) -> bytes:
    vmad = struct.pack("<hh", 6, 2)
    vmad += struct.pack("<h", 1)

    script_name = b"MixedPropsScript"
    vmad += struct.pack("<H", len(script_name)) + script_name
    vmad += bytes([1])
    vmad += struct.pack("<H", 4)

    pname = b"MyStringProp"
    vmad += struct.pack("<H", len(pname)) + pname
    vmad += bytes([2, 1])
    sval = b"hello merge world"
    vmad += struct.pack("<H", len(sval)) + sval

    pname = b"MyFloatProp"
    vmad += struct.pack("<H", len(pname)) + pname
    vmad += bytes([4, 1])
    vmad += struct.pack("<f", 3.140000104904175)

    pname = b"MyBoolProp"
    vmad += struct.pack("<H", len(pname)) + pname
    vmad += bytes([5, 1])
    vmad += bytes([1])

    pname = b"MyObjectProp"
    vmad += struct.pack("<H", len(pname)) + pname
    vmad += bytes([1, 1])
    vmad += struct.pack("<Hh", 0, -1)
    vmad += struct.pack("<I", object_formid)

    return vmad


def main():
    assert _vmad_value_size(0, b"", 0) == 0, "None (type 0) should be zero-length"
    assert _vmad_value_size(3, b"\x01\x02\x03\x04", 0) == 4, "Int (type 3) should be 4 bytes"
    assert _vmad_value_size(4, b"\x01\x02\x03\x04", 0) == 4, "Float (type 4) should be 4 bytes"
    assert _vmad_value_size(5, b"\x01", 0) == 1, "Bool (type 5) should be 1 byte"
    str_data = struct.pack("<H", 5) + b"hello"
    assert _vmad_value_size(2, str_data, 0) == 7, "String (type 2) should be 2+len bytes"
    assert _vmad_value_size(8, b"\x00\x00\x00\x00", 0) is None, "fabricated type 8 must no longer be treated as a known fixed-size type"
    print("OK: _vmad_value_size matches the real VMAD property-type enum")

    original_formid = 0x01000900
    remapped_formid = 0x02000123

    def remap(form_id):
        assert form_id == original_formid, f"remap() called with unexpected formid {hex(form_id)}"
        return remapped_formid

    vmad = build_vmad_with_mixed_properties(original_formid)
    new_bytes, trailing_start = fix_vmad_scripts(vmad, remap)

    assert trailing_start == len(vmad), (
        f"fix_vmad_scripts left {len(vmad) - trailing_start} trailing byte(s) unparsed -- "
        f"a property before the Object property was mis-sized"
    )
    assert len(new_bytes) == len(vmad), "output length must match input length (no bytes gained/lost)"
    print("OK: full VMAD subrecord parsed with no opaque trailing bytes")

    assert new_bytes[-4:] == struct.pack("<I", remapped_formid), "Object property FormID was not remapped correctly"
    assert new_bytes[:-8] == vmad[:-8], "bytes before the Object property's FormID changed -- a preceding property was mis-sized"
    assert new_bytes[-8:-4] == vmad[-8:-4], "unused/alias bytes before the FormID changed unexpectedly"
    print("OK: String/Float/Bool properties correctly sized -- Object FormID remapped without desyncing anything")

    print("\nALL VMAD PROPERTY-TYPE TESTS PASSED")


if __name__ == "__main__":
    main()
