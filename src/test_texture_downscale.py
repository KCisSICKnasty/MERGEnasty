import sys

sys.path.insert(0, ".")

import os

from mergenasty import paths
from mergenasty.assets import AssetMergeReport, _dds_size, _downscale_textures
from mergenasty.ba2.archive import _build_dds


def _dds(w, h, mips=1):
    raw = b"\x40\x80\xc0\xff" * (w * h)
    return _build_dds(h, w, mips, 87, [(0, 0, len(raw), 0, 0, 0)], raw)


def test_downscale_with_real_texconv():
    texconv = paths.texconv_path()
    if os.name != "nt" or not os.path.isfile(texconv):
        print("SKIP: texconv.exe only runs on Windows")
        return
    loose = {"textures\\big_d.dds": _dds(512, 256), "textures\\small_d.dds": _dds(128, 128), "meshes\\x.nif": b"nif"}
    small = loose["textures\\small_d.dds"]
    report = AssetMergeReport()
    _downscale_textures(loose, report, texconv, 256)
    assert _dds_size(loose["textures\\big_d.dds"])[:2] == (256, 128), _dds_size(loose["textures\\big_d.dds"])
    assert loose["textures\\small_d.dds"] == small
    assert loose["meshes\\x.nif"] == b"nif"
    assert len(report.textures_downscaled) == 1 and not report.downscale_failed
    print("OK: oversized texture halved keeping aspect, smaller ones and non-textures untouched")


def test_downscale_off_and_missing_tool():
    loose = {"textures\\big_d.dds": _dds(64, 64)}
    before = dict(loose)
    report = AssetMergeReport()
    _downscale_textures(loose, report, "C:\\nope\\texconv.exe", None)
    assert loose == before and not report.textures_downscaled
    _downscale_textures(loose, report, "C:\\nope\\texconv.exe", 32)
    assert loose == before and report.downscale_failed == ["textures\\big_d.dds"]
    print("OK: off by default; a missing texconv is reported and the file kept")


if __name__ == "__main__":
    test_downscale_with_real_texconv()
    test_downscale_off_and_missing_tool()
    print("\nALL TEXTURE DOWNSCALE TESTS PASSED")
