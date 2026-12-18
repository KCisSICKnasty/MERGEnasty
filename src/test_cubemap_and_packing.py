"""
Regression tests for two features added after the second big feature
request (BA2 Archive Version Patcher research, loose-vs-BA2 packaging
toggle, Fix Cubemaps): the loose-vs-BA2 packaging choice in
assets.merge_assets, and the cubemap-DDS detection + texconv.exe-based fix
(ported from the community "Fix Cubemaps" xEdit script's own approach --
shell out to Microsoft's texconv rather than hand-rolling a DDS codec --
after reading FixCubemaps.pas to confirm that's genuinely what it does and
that DDS cubemap detection only needs the header, not full pixel decoding).

The real texconv.exe (bundled, MIT licensed, see assets/tools/texconv/) is
a Windows PE binary and can't run in this Linux test environment, so these
tests use a small stand-in script that mimics texconv's exact CLI contract
(reads one input path, writes an output file with the SAME basename into
the given -o directory) to prove MERGEnasty's own invocation/plumbing is
correct, independent of texconv itself actually being runnable here.
"""
import sys

sys.path.insert(0, ".")

import os
import shutil
import stat
import struct
import tempfile

from mergenasty.assets import (
    _dds_caps2, _is_cubemap_dds, _fix_cubemaps_if_needed, _add_with_collision_check, merge_assets,
    AssetMergeReport, _DDSCAPS2_CUBEMAP,
)
from mergenasty.ba2 import archive as ba2


def test_asset_paths_are_deduplicated_case_insensitively():
    bucket = {}
    keys = {}
    report = AssetMergeReport()
    _add_with_collision_check(bucket, keys, "textures\\AML\\item_d.dds", b"first", "SourceA", report)
    _add_with_collision_check(bucket, keys, "Textures\\AML\\ITEM_D.dds", b"last", "SourceB", report)
    assert bucket == {"Textures\\AML\\ITEM_D.dds": b"last"}
    assert keys == {"textures\\aml\\item_d.dds": "Textures\\AML\\ITEM_D.dds"}
    assert report.overwritten_collisions == [
        "textures\\AML\\item_d.dds -> Textures\\AML\\ITEM_D.dds (overwritten by SourceB)"
    ]
    print("OK: case-only asset path collisions collapse to the last source's spelling and bytes")


def make_dds(is_cubemap: bool, marker: bytes = b"\x00") -> bytes:
    header = bytearray(124)
    struct.pack_into("<I", header, 0, 124)
    caps2 = _DDSCAPS2_CUBEMAP if is_cubemap else 0
    struct.pack_into("<I", header, 108, caps2)
    return b"DDS " + bytes(header) + marker


def test_dds_cubemap_detection():
    assert _dds_caps2(make_dds(True)) == _DDSCAPS2_CUBEMAP
    assert _dds_caps2(make_dds(False)) == 0
    assert _is_cubemap_dds(make_dds(True)) is True
    assert _is_cubemap_dds(make_dds(False)) is False
    assert _is_cubemap_dds(b"not a dds file at all") is False
    assert _is_cubemap_dds(b"DDS " + b"\x00" * 50) is False
    print("OK: cubemap detection reads the real DDSCAPS2_CUBEMAP flag and rejects non-DDS/short data")


FAKE_TEXCONV_SH = """#!/bin/bash
# Stand-in for texconv.exe's CLI contract as MERGEnasty invokes it:
#   ... -o <outdir> <inputfile>
# i.e. the last two arguments are always the output directory then the
# input file path. Copy the input to <outdir>/<basename of input>, like
# texconv would produce an output file named after the input.
set -e
args=("$@")
n=${#args[@]}
infile="${args[$((n-1))]}"
outdir="${args[$((n-2))]}"
mkdir -p "$outdir"
cp "$infile" "$outdir/$(basename "$infile")"
# Append a marker so the test can tell the "fixed" output apart from the input.
printf 'FIXED' >> "$outdir/$(basename "$infile")"
"""


FAKE_TEXCONV_PY = """import os, shutil, sys
infile, outdir = sys.argv[-1], sys.argv[-2]
os.makedirs(outdir, exist_ok=True)
dst = os.path.join(outdir, os.path.basename(infile))
shutil.copyfile(infile, dst)
with open(dst, "ab") as fh:
    fh.write(b"FIXED")
"""


def _make_fake_texconv(tmp_dir: str) -> str:
    if os.name == "nt":
        py = os.path.join(tmp_dir, "fake_texconv.py")
        with open(py, "w") as fh:
            fh.write(FAKE_TEXCONV_PY)
        path = os.path.join(tmp_dir, "fake_texconv.cmd")
        with open(path, "w") as fh:
            fh.write('@"%s" -I "%s" %%*\n' % (sys.executable, py))
        return path
    path = os.path.join(tmp_dir, "fake_texconv.sh")
    with open(path, "w") as fh:
        fh.write(FAKE_TEXCONV_SH)
    st = os.stat(path)
    os.chmod(path, st.st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return path


def test_cubemap_fix_invoked_only_for_cubemaps_and_reported():
    tmp = tempfile.mkdtemp()
    try:
        fake_texconv = _make_fake_texconv(tmp)
        cubemap_data = make_dds(True, marker=b"ORIGINAL_CUBEMAP")
        ordinary_data = make_dds(False, marker=b"ORIGINAL_ORDINARY")
        loose = {
            "textures\\reflections\\chrome_e.dds": cubemap_data,
            "textures\\armor\\vault_suit_d.dds": ordinary_data,
            "meshes\\armor\\vault_suit.nif": b"not a texture at all",
        }
        report = AssetMergeReport()
        _fix_cubemaps_if_needed(loose, report, fake_texconv, enabled=True)

        assert loose["textures\\reflections\\chrome_e.dds"] == cubemap_data + b"FIXED", \
            "the cubemap must have been run through the fix tool"
        assert loose["textures\\armor\\vault_suit_d.dds"] == ordinary_data, \
            "a non-cubemap DDS must never be touched"
        assert loose["meshes\\armor\\vault_suit.nif"] == b"not a texture at all", \
            "non-.dds files must never be touched"
        assert report.cubemaps_fixed == ["textures\\reflections\\chrome_e.dds"]
        assert not report.cubemap_fix_unavailable
        print("OK: only the actual cubemap was fixed, correctly reported, everything else untouched")
    finally:
        shutil.rmtree(tmp)


def test_cubemap_fix_unavailable_is_reported_not_crashed():
    loose = {"textures\\reflections\\chrome_e.dds": make_dds(True)}
    report = AssetMergeReport()
    missing_texconv = "/definitely/does/not/exist/texconv.exe"
    _fix_cubemaps_if_needed(loose, report, missing_texconv, enabled=True)
    assert report.cubemap_fix_unavailable is True
    assert not report.cubemaps_fixed
    assert loose["textures\\reflections\\chrome_e.dds"] == make_dds(True)
    print("OK: a missing texconv.exe is reported, not a crash, and the untouched file is still carried through")


def test_cubemap_fix_disabled_leaves_everything_untouched():
    cubemap_data = make_dds(True)
    loose = {"textures\\reflections\\chrome_e.dds": cubemap_data}
    report = AssetMergeReport()
    _fix_cubemaps_if_needed(loose, report, "/does/not/matter", enabled=False)
    assert loose["textures\\reflections\\chrome_e.dds"] == cubemap_data
    assert not report.cubemaps_fixed and not report.cubemap_fix_unavailable
    print("OK: fix_cubemaps=False skips the scan entirely (no report noise, no touching)")


def test_pack_general_into_ba2_toggle_packs_source_ba2_content():
    tmp = tempfile.mkdtemp()
    try:
        mod_dir = os.path.join(tmp, "TestMod")
        os.makedirs(mod_dir)
        entries = [ba2.Ba2File(name="Scripts\\MyScript.pex", data=b"fake compiled script bytes")]
        with open(os.path.join(mod_dir, "TestMod - Main.ba2"), "wb") as fh:
            fh.write(ba2.write_archive_gnrl(entries))

        main_ba2, loose, report = merge_assets([mod_dir], "Merged", fix_cubemaps=False)
        assert main_ba2 is not None, "default (pack_general_into_ba2=True) must still build a Main.ba2"
        assert not any(k.replace("/", "\\") == "Scripts\\MyScript.pex" for k in loose)

        main_ba2_off, loose_off, report_off = merge_assets(
            [mod_dir], "Merged", pack_general_into_ba2=False, fix_cubemaps=False)
        assert main_ba2_off is None, "pack_general_into_ba2=False must produce no Main.ba2 at all"
        matching = [k for k in loose_off if k.replace("/", "\\") == "Scripts\\MyScript.pex"]
        assert matching, f"the script must instead be extracted and carried through loose: {list(loose_off)}"
        assert loose_off[matching[0]] == b"fake compiled script bytes"
        assert report_off.general_kept_loose_bytes == len(b"fake compiled script bytes")
        print("OK: a source's pre-packed GNRL .ba2 content follows the toggle both ways")
    finally:
        shutil.rmtree(tmp)


def test_already_loose_content_is_never_packed_either_way():
    tmp = tempfile.mkdtemp()
    try:
        mod_dir = os.path.join(tmp, "TestMod")
        scripts_dir = os.path.join(mod_dir, "Scripts")
        os.makedirs(scripts_dir)
        with open(os.path.join(scripts_dir, "MyScript.pex"), "wb") as fh:
            fh.write(b"already-loose compiled script bytes")

        main_ba2, loose, report = merge_assets([mod_dir], "Merged", fix_cubemaps=False)
        assert main_ba2 is None, (
            "no Main.ba2 should be built at all -- there's no pre-packed source "
            "content to repack, and an already-loose file must never be folded in"
        )
        matching = [k for k in loose if k.replace("/", "\\") == "Scripts\\MyScript.pex"]
        assert matching and loose[matching[0]] == b"already-loose compiled script bytes", (
            f"expected the already-loose script to stay loose: {list(loose)}"
        )

        main_ba2_off, loose_off, report_off = merge_assets(
            [mod_dir], "Merged", pack_general_into_ba2=False, fix_cubemaps=False)
        assert main_ba2_off is None
        matching_off = [k for k in loose_off if k.replace("/", "\\") == "Scripts\\MyScript.pex"]
        assert matching_off and loose_off[matching_off[0]] == b"already-loose compiled script bytes"
        print("OK: an already-loose packable asset stays loose no matter what "
              "pack_general_into_ba2 is set to")
    finally:
        shutil.rmtree(tmp)


def test_f4se_dll_never_packed():
    tmp = tempfile.mkdtemp()
    try:
        mod_dir = os.path.join(tmp, "TestMod")
        f4se_dir = os.path.join(mod_dir, "F4SE", "Plugins")
        os.makedirs(f4se_dir)
        with open(os.path.join(f4se_dir, "SomePlugin.dll"), "wb") as fh:
            fh.write(b"native binary bytes")

        main_ba2, loose, report = merge_assets([mod_dir], "Merged", fix_cubemaps=False)
        matching = [k for k in loose if k.replace("/", "\\") == "F4SE\\Plugins\\SomePlugin.dll"]
        assert matching, f"F4SE DLL must always be carried loose: {list(loose)}"
        assert any(d.replace("/", "\\") == "F4SE\\Plugins\\SomePlugin.dll" for d in report.f4se_dlls), report.f4se_dlls
        print("OK: an F4SE plugin DLL is never packed into Main.ba2 even when packing is requested")
    finally:
        shutil.rmtree(tmp)


def main():
    test_dds_cubemap_detection()
    test_cubemap_fix_invoked_only_for_cubemaps_and_reported()
    test_cubemap_fix_unavailable_is_reported_not_crashed()
    test_cubemap_fix_disabled_leaves_everything_untouched()
    test_pack_general_into_ba2_toggle_packs_source_ba2_content()
    test_already_loose_content_is_never_packed_either_way()
    test_f4se_dll_never_packed()
    print("\nALL CUBEMAP / PACKAGING-TOGGLE TESTS PASSED")


if __name__ == "__main__":
    main()
