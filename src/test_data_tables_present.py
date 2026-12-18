import sys

sys.path.insert(0, ".")

from mergenasty.esp import fieldmap, xeditschema


def test_tables_load():
    assert len(fieldmap._ctda_funcs()) >= 400, "fo4_ctda_functions.json missing or empty"
    assert len(fieldmap._load_schema()) >= 400, "fo4_formid_schema.json missing or empty"
    assert len(xeditschema._load()) >= 2000, "fo4_xedit_layouts.json missing or empty"
    print("OK: CTDA function table, FormID schema and xEdit layouts are present")


if __name__ == "__main__":
    test_tables_load()
    print("\nALL DATA TABLE TESTS PASSED")
