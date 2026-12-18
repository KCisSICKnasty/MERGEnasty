"""
Asset merging: combines every source mod folder's BA2 archives + loose files
into one package for the merged plugin, renaming things to match the new
plugin's name and fixing folder structure along the way.

Each "source" is a mod folder (as MO2/Vortex lay mods out: one folder per
mod, containing that mod's .esp/.esm/.esl plus any of its own .ba2 archives
and/or loose Meshes/Textures/Materials/Sound/Scripts/etc. folders). This is
deliberately how zMerge/zEdit itself scopes a merge (per-mod, not "whatever
happens to be in the virtual Data folder right now"), because it's the only
generically reliable way to know which files belong to which source without
guessing.

Rules:
  * BA2 "general" archives (GNRL: materials, scripts, strings, sounds, etc.)
    from every source are extracted, and -- by default, see
    merge_assets(pack_general_into_ba2) -- repacked into ONE new
    "<output> - Main.ba2". Pass pack_general_into_ba2=False to extract that
    content to loose files instead (no Main.ba2 at all). This toggle only
    ever applies to content that arrived pre-packed in a source's own .ba2
    archive -- a file that arrived loose in a source folder always stays
    loose here either way (see the "predictable, minimal superset of what
    went in" rule below), so the default (True) reproduces byte-for-byte
    the same behavior every previous MERGEnasty release had for a source
    with no .ba2 at all.
  * BA2 texture archives (DX10) are ALWAYS extracted to LOOSE .dds files
    instead of being repacked into a new DX10 archive, regardless of
    pack_general_into_ba2 -- rebuilding a fully compliant chunked DX10
    archive byte-for-byte is a much riskier operation than just dropping
    the textures in loose (which Fallout 4 supports natively; it's
    slightly less optimal for load times, not any less correct). Any
    texture that's a malformed cubemap gets fixed in place -- see
    merge_assets(fix_cubemaps) / _fix_cubemaps_if_needed.
  * A file that arrived loose in a source folder (never inside that
    source's own .ba2) is ALWAYS carried through loose here too, whatever
    pack_general_into_ba2 is set to. MERGEnasty does not pack previously-
    loose files itself, so the merged output's shape stays a predictable,
    minimal superset of what went in -- only content packing decisions the
    source mods themselves already made are ever changed.
  * Non-packable loose files (anything not in _GNRL_PACKABLE_EXT -- config
    files, .ini/.json under Interface, and similar) are always copied
    through as-is, never packed, regardless of pack_general_into_ba2.
  * F4SE plugin DLLs (F4SE\\Plugins\\*.dll) are copied through unchanged
    and NEVER packed into a BA2 either way -- they're independent native
    binaries the game loads directly from disk, not something a virtual
    BA2 filesystem entry could stand in for.
  * On a filename collision between two sources, paths are compared using
    Windows case-insensitive path rules. The LAST listed source wins (matching
    the same "last plugin wins" convention used for record conflicts) and a
    warning is recorded if bytes differ or path casing changes.
"""
from __future__ import annotations

import fnmatch
import os
import re
import struct
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import PureWindowsPath
from typing import Dict, List, Optional, Tuple

from .ba2 import archive as ba2


@dataclass
class AssetMergeReport:
    ba2_general_sources: List[str] = field(default_factory=list)
    ba2_texture_sources: List[str] = field(default_factory=list)
    loose_file_count: int = 0
    textures_dropped_loose: int = 0
    overwritten_collisions: List[str] = field(default_factory=list)
    f4se_dlls: List[str] = field(default_factory=list)
    main_ba2_size: int = 0
    unpacked_general_bytes: int = 0
    fragment_files_renamed: List[str] = field(default_factory=list)
    scripts_possibly_stale: List[str] = field(default_factory=list)
    textures_ba2: Optional[bytes] = None
    textures_ba2_count: int = 0
    loose_packed_count: int = 0
    pack_errors: List[str] = field(default_factory=list)
    general_kept_loose_bytes: int = 0
    cubemaps_fixed: List[str] = field(default_factory=list)
    cubemap_fix_unavailable: bool = False
    facegen_remapped: List[str] = field(default_factory=list)
    voice_remapped: int = 0
    facegen_nif_paths_rewritten: int = 0
    plugin_path_unmatched: List[str] = field(default_factory=list)
    plugin_path_dropped: List[str] = field(default_factory=list)
    nif_rewrite_errors: List[str] = field(default_factory=list)
    textures_downscaled: List[str] = field(default_factory=list)
    downscale_failed: List[str] = field(default_factory=list)


_SKIP_EXT = {".esp", ".esm", ".esl", ".ini", ".txt", ".md"}

_GNRL_PACKABLE_EXT = {
    ".nif", ".pex", ".psc", ".bgsm", ".bgem", ".wav", ".xwm", ".fuz",
    ".swf", ".seq", ".hkx", ".strings", ".dlstrings", ".ilstrings",
}

PACKABLE_LOOSE_THRESHOLD = 250 * 1024 * 1024


def _gnrl_packable(rel: str) -> bool:
    """Whether a loose file belongs in a general BA2. AnimTextData .txt files
    count: Bethesda ships every one inside Fallout4 - Animations.ba2 and the
    DLC/Creation Main archives."""
    ext = os.path.splitext(rel)[1].lower()
    if ext in _GNRL_PACKABLE_EXT:
        return True
    return ext == ".txt" and rel.replace("/", "\\").lower().startswith("meshes\\animtextdata\\")


_FRAGMENT_FORMID_RE = re.compile(r"(?<![0-9A-Fa-f])([0-9A-Fa-f]{8})(?![0-9A-Fa-f])")


def _rename_fragment_if_needed(rel_path: str, rename_map: Optional[Dict[str, str]],
                                report: "AssetMergeReport") -> str:
    """If `rel_path` is a compiled/source script under a "Fragments" folder
    and its filename embeds an old FormID this merge renumbered, returns the
    path with that FormID swapped for the record's new one (see
    MergeEngine.fragment_rename_map for why this matters). Otherwise returns
    rel_path unchanged."""
    if not rename_map:
        return rel_path
    ext = os.path.splitext(rel_path)[1].lower()
    if ext not in (".pex", ".psc"):
        return rel_path
    parts = rel_path.replace("/", "\\").lower().split("\\")
    if "fragments" not in parts:
        return rel_path
    directory, filename = os.path.split(rel_path)
    base, fext = os.path.splitext(filename)
    for m in _FRAGMENT_FORMID_RE.finditer(base):
        old_hex = m.group(1).upper()
        new_hex = rename_map.get(old_hex)
        if new_hex is not None:
            new_base = base[:m.start(1)] + new_hex + base[m.end(1):]
            new_rel = os.path.join(directory, new_base + fext) if directory else new_base + fext
            report.fragment_files_renamed.append(f"{filename} -> {new_base + fext}")
            return new_rel
    return rel_path


_PLUGIN_PATH_RE = re.compile(
    r"^(?P<pre>(?:data[\\/])?(?:"
    r"meshes[\\/]actors[\\/]character[\\/]facegendata[\\/]facegeom|"
    r"textures[\\/]actors[\\/]character[\\/]facecustomization|"
    r"sound[\\/]voice))"
    r"(?P<sep>[\\/])(?P<plugin>[^\\/]+\.es[pml])(?P<rest>[\\/].+)$",
    re.IGNORECASE,
)
_PATH_ID_RE = re.compile(r"(?<![0-9A-Fa-f])([0-9A-Fa-f]{8})(?=(?:_[^\\/]*)?\.[^.\\/]+$)")


class PluginPathRemapper:
    def __init__(self, plugin_maps: Dict[str, Dict[int, int]], output_plugin: str, drop_orphans: bool = False):
        self.output_plugin = output_plugin
        self.drop_orphans = drop_orphans
        self._maps: Dict[str, Dict[int, int]] = {}
        for name, mapping in plugin_maps.items():
            self._maps[name.lower()] = mapping
            self._maps.setdefault(os.path.splitext(name.lower())[0], mapping)

    def _lookup(self, plugin: str) -> Optional[Dict[int, int]]:
        key = plugin.lower()
        if key in self._maps:
            return self._maps[key]
        return self._maps.get(os.path.splitext(key)[0])

    def is_merged(self, plugin: str) -> bool:
        return self._lookup(plugin) is not None

    def remap_id_text(self, plugin: str, text: str) -> Tuple[str, bool]:
        mapping = self._lookup(plugin)
        m = _PATH_ID_RE.search(text)
        if mapping is None or not m:
            return text, False
        old_hex = m.group(1)
        new_local = mapping.get(int(old_hex, 16) & 0x00FFFFFF)
        if new_local is None:
            return text, False
        new_hex = f"{(int(old_hex, 16) & 0xFF000000) | new_local:08X}"
        if old_hex.islower():
            new_hex = new_hex.lower()
        return text[:m.start(1)] + new_hex + text[m.end(1):], True

    def remap(self, rel_path: str) -> Tuple[str, Optional[str], bool]:
        m = _PLUGIN_PATH_RE.match(rel_path)
        if not m or not self.is_merged(m.group("plugin")):
            return rel_path, None, False
        rest, matched = self.remap_id_text(m.group("plugin"), m.group("rest"))
        kind = m.group("pre").lower().replace("/", "\\").split("\\")[-1]
        new = m.group("pre") + m.group("sep") + self.output_plugin + rest
        return new, kind, matched

    def remap_texture_path(self, path: str) -> str:
        low = path.lower().replace("/", "\\")
        i = low.find("facecustomization\\")
        if i < 0:
            return path
        head = path[:i + len("facecustomization\\")]
        tail = path[i + len("facecustomization\\"):]
        sep = tail.find("\\") if "\\" in tail else tail.find("/")
        if sep < 0:
            return path
        plugin, rest = tail[:sep], tail[sep:]
        if not self.is_merged(plugin):
            return path
        rest, _ = self.remap_id_text(plugin, rest)
        return head + self.output_plugin + rest


def _apply_plugin_path_remap(name: str, data: bytes, remapper: Optional[PluginPathRemapper],
                             report: "AssetMergeReport") -> Tuple[Optional[str], bytes]:
    if remapper is None:
        return name, data
    new_name, kind, matched = remapper.remap(name)
    if kind is None:
        return name, data
    if not matched:
        if remapper.drop_orphans:
            report.plugin_path_dropped.append(name)
            return None, data
        report.plugin_path_unmatched.append(name)
    if kind == "voice":
        report.voice_remapped += 1
    else:
        report.facegen_remapped.append(f"{name} -> {new_name}")
    if kind == "facegeom" and new_name.lower().endswith(".nif"):
        from . import nif
        try:
            data, n = nif.rewrite_texture_paths(data, remapper.remap_texture_path)
            report.facegen_nif_paths_rewritten += n
        except (nif.NifError, UnicodeError) as e:
            report.nif_rewrite_errors.append(f"{name}: {e}")
    return new_name, data


_PEX_SCAN_MAX_SIZE = 8 * 1024 * 1024


def _scan_pex_for_stale_refs(rel_path: str, data: bytes, rename_map: Optional[Dict[str, str]],
                              report: "AssetMergeReport") -> None:
    """Flags (doesn't touch) a compiled script whose bytecode still contains
    the raw bytes of one of its own source's OLD FormIDs, post-renumbering.
    Deliberately detection-only -- see the AssetMergeReport.scripts_possibly_stale
    docstring for why MERGEnasty doesn't attempt to patch this itself."""
    if not rename_map or not data or len(data) > _PEX_SCAN_MAX_SIZE:
        return
    if not rel_path.lower().endswith(".pex"):
        return
    old_ints = {int(old_hex, 16): (old_hex, new_hex) for old_hex, new_hex in rename_map.items()}
    if not old_ints:
        return
    for offset in range(0, len(data) - 3):
        val = int.from_bytes(data[offset:offset + 4], "little")
        hit = old_ints.get(val)
        if hit is not None:
            old_hex, new_hex = hit
            report.scripts_possibly_stale.append(
                f"{rel_path} -- contains its source's OLD FormID {old_hex} (renumbered to {new_hex})"
            )
            break


def _iter_loose_files(root: str):
    for dirpath, dirnames, filenames in os.walk(root):
        for fn in filenames:
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root)
            ext = os.path.splitext(fn)[1].lower()
            if ext == ".ba2":
                continue
            if ext in _SKIP_EXT and os.path.dirname(rel) in ("", "."):
                continue
            yield rel, full


_DDS_MAGIC = b"DDS "
_DDSCAPS2_CUBEMAP = 0x200


def _dds_caps2(data: bytes) -> Optional[int]:
    """Returns the DDS_HEADER's dwCaps2 field, or None if `data` isn't a
    DDS file this can confidently parse. Layout (verified against
    Microsoft's public DDS_HEADER documentation): 4-byte "DDS " magic,
    then a 124-byte DDS_HEADER whose first field (dwSize) must read back
    as 124 -- checked here as a sanity guard, not just trusted -- with
    dwCaps2 at header-relative offset 108 (i.e. absolute file offset
    4 + 108 = 112). Read-only: never used to modify a file, only to decide
    whether it's a cubemap that needs the texconv fix below."""
    if len(data) < 4 + 124 or data[0:4] != _DDS_MAGIC:
        return None
    (hdr_size,) = struct.unpack_from("<I", data, 4)
    if hdr_size != 124:
        return None
    (caps2,) = struct.unpack_from("<I", data, 4 + 108)
    return caps2


def _is_cubemap_dds(data: bytes) -> bool:
    caps2 = _dds_caps2(data)
    return caps2 is not None and bool(caps2 & _DDSCAPS2_CUBEMAP)


def _run_texconv_cubemap_fix(dds_bytes: bytes, texconv_exe: str) -> Optional[bytes]:
    """Re-encodes one cubemap DDS via texconv.exe (Microsoft's DirectXTex
    command-line converter, MIT licensed, bundled with MERGEnasty -- see
    paths.texconv_path) using the exact parameters the community "Fix
    Cubemaps" xEdit script uses: Fallout 4 requires every cubemap to be a
    128x128, mipmapped, UNCOMPRESSED DDS with the cubemap caps flags set
    (loaded as a texture array by the engine), and many mod authors' (and
    even some of Bethesda's own) cubemaps don't meet that spec, which
    causes unpredictable rendering. This always re-encodes a detected
    cubemap rather than trying to first guess whether it's already
    correctly formatted -- texconv is cheap, and a wrong "already fine"
    guess is worse than a redundant but harmless re-encode.

    Returns the reformatted DDS bytes, or None if texconv couldn't be run
    at all (not found, not executable on this platform, crashed, timed
    out) -- callers must treat None as "the fix could not be attempted",
    never as "no fix was needed", and report it rather than silently carry
    the untouched (possibly broken) cubemap through."""
    if not os.path.isfile(texconv_exe):
        return None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            in_path = os.path.join(tmp, "cubemap_in.dds")
            out_dir = os.path.join(tmp, "out")
            os.makedirs(out_dir, exist_ok=True)
            with open(in_path, "wb") as fh:
                fh.write(dds_bytes)
            subprocess.run(
                [texconv_exe, "-f", "B8G8R8A8_UNORM", "-m", "8", "-y",
                 "-w", "128", "-h", "128", "-o", out_dir, in_path],
                check=True, capture_output=True, timeout=60,
            )
            out_path = os.path.join(out_dir, "cubemap_in.dds")
            if not os.path.isfile(out_path):
                return None
            with open(out_path, "rb") as fh:
                return fh.read()
    except (OSError, subprocess.SubprocessError):
        return None


def _dds_size(data: bytes) -> Optional[Tuple[int, int, int]]:
    if len(data) < 128 or data[0:4] != _DDS_MAGIC:
        return None
    height, width = struct.unpack_from("<II", data, 12)
    mips = struct.unpack_from("<I", data, 28)[0]
    return width, height, mips


def _run_texconv_downscale(dds_bytes: bytes, texconv_exe: str, w: int, h: int, mips: int) -> Optional[bytes]:
    if not os.path.isfile(texconv_exe):
        return None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            in_path = os.path.join(tmp, "tex_in.dds")
            out_dir = os.path.join(tmp, "out")
            os.makedirs(out_dir, exist_ok=True)
            with open(in_path, "wb") as fh:
                fh.write(dds_bytes)
            subprocess.run(
                [texconv_exe, "-w", str(w), "-h", str(h), "-m", str(max(mips, 0)), "-y",
                 "-o", out_dir, in_path],
                check=True, capture_output=True, timeout=600,
            )
            out_path = os.path.join(out_dir, "tex_in.dds")
            if not os.path.isfile(out_path):
                return None
            with open(out_path, "rb") as fh:
                return fh.read()
    except (OSError, subprocess.SubprocessError):
        return None


def _downscale_textures(loose: Dict[str, bytes], report: "AssetMergeReport", texconv_exe: str,
                        max_size: Optional[int]) -> None:
    if not max_size:
        return
    for name in list(loose.keys()):
        if not name.lower().endswith(".dds"):
            continue
        info = _dds_size(loose[name])
        if info is None or _is_cubemap_dds(loose[name]):
            continue
        w, h, mips = info
        if max(w, h) <= max_size:
            continue
        f = 1
        while max(w // f, h // f) > max_size:
            f *= 2
        nw, nh = max(w // f, 1), max(h // f, 1)
        out = _run_texconv_downscale(loose[name], texconv_exe, nw, nh, 0 if mips > 1 else 1)
        if out is None:
            report.downscale_failed.append(name)
            continue
        loose[name] = out
        report.textures_downscaled.append(f"{name} ({w}x{h} -> {nw}x{nh})")


def _fix_cubemaps_if_needed(loose: Dict[str, bytes], report: "AssetMergeReport",
                             texconv_exe: str, enabled: bool) -> None:
    if not enabled:
        return
    for name in list(loose.keys()):
        if not name.lower().endswith(".dds"):
            continue
        data = loose[name]
        if not _is_cubemap_dds(data):
            continue
        fixed = _run_texconv_cubemap_fix(data, texconv_exe)
        if fixed is None:
            report.cubemap_fix_unavailable = True
            continue
        loose[name] = fixed
        report.cubemaps_fixed.append(name)


def merge_assets(source_folders: List[str], output_name: str,
                  fragment_rename_maps: Optional[List[Optional[Dict[str, str]]]] = None,
                  pack_general_into_ba2: bool = True,
                  fix_cubemaps: bool = True, texconv_exe: Optional[str] = None,
                  pack_loose: bool = False, pack_textures: bool = False,
                  exclude_assets: Optional[List[str]] = None,
                  plugin_path_remapper: Optional[PluginPathRemapper] = None,
                  max_texture_size: Optional[int] = None,
                  extra_general: Optional[Dict[str, bytes]] = None,
                  ) -> Tuple[bytes, Dict[str, bytes], AssetMergeReport]:
    """Returns (main_ba2_bytes_or_None, {relative_path: bytes} for everything
    else that should land in the package as loose files, report).

    fragment_rename_maps, if given, is parallel to source_folders: for each
    source, {old_8hex_formid: new_8hex_formid} for every record that source's
    own plugin authored and the merge renumbered (from
    MergeEngine.fragment_rename_map). Any compiled/source script under a
    "Fragments" folder whose filename embeds one of those old FormIDs gets
    renamed to the new one on the way into the package -- see
    _rename_fragment_if_needed for why.

    pack_general_into_ba2 (default True, matching every previous MERGEnasty
    release's only behavior -- backward compatible): whether "general"
    assets (meshes, scripts, sounds, materials, strings -- anything that
    isn't a texture; see the module docstring for why textures always stay
    loose regardless of this setting) end up packed into one
    "<output> - Main.ba2" or carried straight through as loose files next
    to the plugin. This ONLY decides what happens to content that arrived
    pre-packed in a source's own .ba2 archive: when True (default), that
    content is repacked into the new Main.ba2; when False, it's extracted
    and left loose instead, so no Main.ba2 is produced at all. Either way,
    content that arrived loose in a source folder (never in that source's
    own .ba2) always stays loose here too -- MERGEnasty does not pack
    previously-loose files itself, so the merged output's shape stays a
    predictable, minimal superset of what went in (see the module
    docstring's "Rules" section). Neither choice is more "correct" --
    packed loads slightly faster and is fewer files to manage; loose is
    simpler to hand-edit/inspect afterward, and some workflows (a merge
    you intend to keep patching in xEdit) prefer it. F4SE plugin DLLs are
    never packed either way (see the module docstring for why).

    fix_cubemaps (default True) and texconv_exe (default None, meaning
    "use the bundled copy", see paths.texconv_path): whether every loose
    .dds file that carries the DDSCAPS2_CUBEMAP header flag gets
    re-encoded to Fallout 4's required cubemap format before the package
    is written -- see _fix_cubemaps_if_needed. Safe to leave on: a
    cubemap that was already correctly formatted comes back byte-different
    but pixel-equivalent (texconv just re-does the same conversion), and
    if texconv can't be run at all (missing, wrong platform) nothing
    breaks -- the untouched file is kept and it's reported instead."""
    report = AssetMergeReport()
    general_files: Dict[str, bytes] = {}
    loose: Dict[str, bytes] = {}
    general_keys: Dict[str, str] = {}
    loose_keys: Dict[str, str] = {}

    for idx, folder in enumerate(source_folders):
        folder_name = os.path.basename(os.path.normpath(folder))
        rename_map = fragment_rename_maps[idx] if fragment_rename_maps else None
        for fn in sorted(os.listdir(folder)):
            full = os.path.join(folder, fn)
            if not os.path.isfile(full) or not fn.lower().endswith(".ba2"):
                continue
            with open(full, "rb") as fh:
                data = fh.read()
            try:
                atype, _version, _count = ba2.archive_type_and_version(data)
            except ba2.Ba2Error:
                continue
            files = ba2.read_archive(data)
            if atype == "GNRL":
                report.ba2_general_sources.append(fn)
                for f in files:
                    name = _rename_fragment_if_needed(f.name, rename_map, report)
                    _scan_pex_for_stale_refs(name, f.data, rename_map, report)
                    name, fdata = _apply_plugin_path_remap(name, f.data, plugin_path_remapper, report)
                    if name is not None:
                        _add_with_collision_check(general_files, general_keys, name, fdata, folder_name, report)
            elif atype == "DX10":
                report.ba2_texture_sources.append(fn)
                for f in files:
                    name, fdata = _apply_plugin_path_remap(f.name, f.data, plugin_path_remapper, report)
                    if name is None:
                        continue
                    _add_with_collision_check(loose, loose_keys, name, fdata, folder_name, report)
                    report.textures_dropped_loose += 1

        for rel, full in _iter_loose_files(folder):
            with open(full, "rb") as fh:
                data = fh.read()
            rel = _rename_fragment_if_needed(rel, rename_map, report)
            _scan_pex_for_stale_refs(rel, data, rename_map, report)
            rel, data = _apply_plugin_path_remap(rel, data, plugin_path_remapper, report)
            if rel is None:
                continue
            _add_with_collision_check(loose, loose_keys, rel, data, folder_name, report)
            report.loose_file_count += 1
            if rel.replace("/", "\\").lower().startswith("f4se\\plugins\\") and rel.lower().endswith(".dll"):
                report.f4se_dlls.append(rel)
            elif _gnrl_packable(rel):
                report.unpacked_general_bytes += len(data)

    for name, data in (extra_general or {}).items():
        _add_with_collision_check(general_files, general_keys, name, data, "generated", report)

    if exclude_assets:
        drop = {str(PureWindowsPath(x)).lower() for x in exclude_assets}
        for bucket in (general_files, loose):
            for k in [k for k in bucket if k.lower() in drop]:
                del bucket[k]

    if pack_loose:
        for name in [n for n in loose if _gnrl_packable(n)
                     and not n.lower().startswith(("f4se\\", "mcm\\"))]:
            _add_with_collision_check(general_files, general_keys, name, loose.pop(name), "loose assets", report)
            loose_keys.pop(name.replace("/", "\\").casefold(), None)
            report.loose_packed_count += 1

    main_ba2 = None
    if general_files:
        if pack_general_into_ba2 or pack_loose:
            from .ba2 import writer as ba2_writer
            main_ba2 = ba2_writer.write_gnrl(list(general_files.items()))
            report.main_ba2_size = len(main_ba2)
        else:
            for name, data in general_files.items():
                loose[name] = data
                report.loose_file_count += 1
            report.general_kept_loose_bytes = sum(len(d) for d in general_files.values())

    if texconv_exe is None:
        from . import paths
        texconv_exe = paths.texconv_path()
    _fix_cubemaps_if_needed(loose, report, texconv_exe, fix_cubemaps)
    _downscale_textures(loose, report, texconv_exe, max_texture_size)

    if pack_textures:
        from .ba2 import writer as ba2_writer
        tex = {}
        for name in [n for n in loose if n.lower().endswith(".dds") and n.lower().startswith("textures\\")]:
            try:
                ba2_writer.dds_info(loose[name])
            except ba2_writer.DdsError as e:
                report.pack_errors.append(f"{name}: left loose ({e})")
                continue
            tex[name] = loose.pop(name)
        if tex:
            report.textures_ba2 = ba2_writer.write_dx10(list(tex.items()))
            report.textures_ba2_count = len(tex)

    return main_ba2, loose, report


def _add_with_collision_check(bucket: Dict[str, bytes], keys: Dict[str, str], name: str, data: bytes,
                              source_label: str, report: AssetMergeReport):
    norm_name = str(PureWindowsPath(name))
    key = norm_name.replace("/", "\\").casefold()
    previous = keys.get(key)
    if previous is not None:
        if bucket[previous] != data or previous != norm_name:
            report.overwritten_collisions.append(f"{previous} -> {norm_name} (overwritten by {source_label})")
        del bucket[previous]
    bucket[norm_name] = data
    keys[key] = norm_name


def write_package(out_dir: str, output_name: str, plugin_bytes: bytes, main_ba2: bytes,
                   loose: Dict[str, bytes], textures_ba2: Optional[bytes] = None) -> str:
    """Writes the merged plugin + assets to out_dir/<output_name>/... and
    returns the path to a zip built from that folder."""
    import zipfile

    pkg_dir = os.path.join(out_dir, output_name)
    os.makedirs(pkg_dir, exist_ok=True)
    with open(os.path.join(pkg_dir, f"{output_name}.esp"), "wb") as fh:
        fh.write(plugin_bytes)
    if main_ba2:
        with open(os.path.join(pkg_dir, f"{output_name} - Main.ba2"), "wb") as fh:
            fh.write(main_ba2)
    if textures_ba2:
        with open(os.path.join(pkg_dir, f"{output_name} - Textures.ba2"), "wb") as fh:
            fh.write(textures_ba2)
    for rel, data in loose.items():
        dest = os.path.join(pkg_dir, *[part for part in rel.replace("\\", "/").split("/") if part])
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as fh:
            fh.write(data)

    zip_path = os.path.join(out_dir, f"{output_name}.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for dirpath, _dirs, filenames in os.walk(pkg_dir):
            for fn in filenames:
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, pkg_dir)
                zf.write(full, os.path.join(output_name, rel))
    return zip_path
