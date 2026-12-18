"""
Regression test for the "loose non-texture assets could have been packed"
report note, added after reviewing the user's own "Scan for folders
eligible for packing.ps1" / "Scan for small BA2s.ps1" utility scripts
(D:\\temporary\\Claude\\Powershell), which use a 250 MB threshold to decide
whether a mod folder's loose meshes/sounds/scripts/materials are worth
archiving into a BA2. MERGEnasty doesn't pack previously-loose files
itself (that would change the shape of its output, and "nothing may be
left out" -- carrying things through as-is is the safer default), but it's
worth telling the user in the report when a merge crosses that same
threshold, using their own number.

Checks:
  * Only non-texture, GNRL-packable extensions (.nif/.pex/.wav/etc.) count
    toward unpacked_general_bytes -- loose .dds textures must NOT count,
    since those are correctly always left loose regardless of size.
  * F4SE plugin DLLs (already tracked separately) don't double-count.
  * main_ba2_size is populated only when a GNRL BA2 was actually produced.
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, ".")

from mergenasty import assets


def main():
    tmp = tempfile.mkdtemp()
    try:
        src_a = os.path.join(tmp, "ModA")
        os.makedirs(os.path.join(src_a, "Meshes"))
        with open(os.path.join(src_a, "Meshes", "big1.nif"), "wb") as f:
            f.write(b"\x00" * (150 * 1024 * 1024))
        with open(os.path.join(src_a, "Meshes", "big2.nif"), "wb") as f:
            f.write(b"\x01" * (110 * 1024 * 1024))

        os.makedirs(os.path.join(src_a, "Textures"))
        with open(os.path.join(src_a, "Textures", "tex.dds"), "wb") as f:
            f.write(b"\x02" * (5 * 1024 * 1024))

        os.makedirs(os.path.join(src_a, "F4SE", "Plugins"))
        with open(os.path.join(src_a, "F4SE", "Plugins", "MyPlugin.dll"), "wb") as f:
            f.write(b"\x03" * (1024 * 1024))

        main_ba2, loose, report = assets.merge_assets([src_a], "TestMerge")

        expected = 260 * 1024 * 1024
        assert report.unpacked_general_bytes == expected, (
            f"expected {expected} unpacked general bytes (2 loose .nif files, "
            f"texture and DLL excluded), got {report.unpacked_general_bytes}"
        )
        assert report.unpacked_general_bytes >= assets.PACKABLE_LOOSE_THRESHOLD, (
            "test fixture must cross the 250MB threshold to be a meaningful check"
        )
        print("OK: loose non-texture, non-DLL bytes tracked correctly:", report.unpacked_general_bytes)

        assert "MyPlugin.dll" not in str(report.unpacked_general_bytes)
        assert any("MyPlugin.dll" in d for d in report.f4se_dlls), "F4SE DLL should be tracked separately"
        print("OK: F4SE plugin DLL tracked separately, not double-counted")

        assert main_ba2 is None
        assert report.main_ba2_size == 0
        print("OK: main_ba2_size stays 0 when no GNRL BA2 sources exist")

        print("\nALL ASSET-PACKING-NOTE TESTS PASSED")
    finally:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
