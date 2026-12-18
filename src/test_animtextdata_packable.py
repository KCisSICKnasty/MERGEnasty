"""
Regression test: AnimTextData .txt files are packed into the general BA2
like Bethesda's own archives (Fallout4 - Animations.ba2, DLC and Creation
Main archives), while other .txt files stay loose.
"""
import sys

sys.path.insert(0, ".")

from mergenasty.assets import _gnrl_packable


def test_packable():
    assert _gnrl_packable("meshes\\AnimTextData\\AnimationOffsets\\123.txt")
    assert _gnrl_packable("Meshes/AnimTextData/SyncAnimData/ResolvedSyncAnimDataX.txt")
    assert _gnrl_packable("meshes\\foo\\bar.nif")
    assert not _gnrl_packable("readme.txt")
    assert not _gnrl_packable("F4SE\\Plugins\\x.ini")
    assert not _gnrl_packable("meshes\\notes.txt")


if __name__ == "__main__":
    test_packable()
    print("ALL ANIMTEXTDATA PACKING TESTS PASSED")
