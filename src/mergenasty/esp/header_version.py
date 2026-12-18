"""Update a plugin's TES4 HEDR version from 0.95 to 1.0 in place, the same
rule as xEdit's PluginVersion095to10.pas: any version above 0.94 and below
0.96 becomes 1.0. Only the four version bytes change; every other byte of
the file is left exactly as it was."""
import os
import struct
from typing import Iterable, List, Optional, Tuple

PLUGIN_EXTS = (".esp", ".esm", ".esl")


def _hedr_offset(data: bytes) -> Optional[int]:
    if len(data) < 24 or data[0:4] != b"TES4":
        return None
    size = struct.unpack_from("<I", data, 4)[0]
    flags = struct.unpack_from("<I", data, 8)[0]
    if flags & 0x00040000:
        return None
    off, end = 24, 24 + size
    while off + 6 <= end:
        code = data[off:off + 4]
        length = struct.unpack_from("<H", data, off + 4)[0]
        if code == b"HEDR":
            return off + 6 if length >= 4 else None
        off += 6 + length
    return None


def read_header_version(data: bytes) -> Optional[float]:
    off = _hedr_offset(data)
    return None if off is None else struct.unpack_from("<f", data, off)[0]


def update_header_bytes(data: bytes) -> Tuple[bytes, Optional[float], bool]:
    off = _hedr_offset(data)
    if off is None:
        return data, None, False
    version = struct.unpack_from("<f", data, off)[0]
    if not (0.94 < version < 0.96):
        return data, version, False
    out = bytearray(data)
    struct.pack_into("<f", out, off, 1.0)
    return bytes(out), version, True


def update_header_file(path: str, dry_run: bool = False) -> Tuple[Optional[float], bool]:
    with open(path, "rb") as f:
        data = f.read()
    new, version, changed = update_header_bytes(data)
    if changed and not dry_run:
        with open(path, "wb") as f:
            f.write(new)
    return version, changed


def iter_plugin_paths(paths: Iterable[str]) -> List[str]:
    found = []
    for p in paths:
        if os.path.isdir(p):
            for root, _dirs, files in os.walk(p):
                for name in sorted(files):
                    if name.lower().endswith(PLUGIN_EXTS):
                        found.append(os.path.join(root, name))
        elif p.lower().endswith(PLUGIN_EXTS):
            found.append(p)
    return found


def update_headers(paths: Iterable[str], log=print, dry_run: bool = False) -> int:
    updated = 0
    log("=== Plugin v0.95 -> v1.0 Updater ===")
    for path in iter_plugin_paths(paths):
        try:
            version, changed = update_header_file(path, dry_run=dry_run)
        except OSError as e:
            log(f"  [ERROR]    {path}: {e}")
            continue
        if changed:
            updated += 1
            log(f"  [{'WOULD UPDATE' if dry_run else 'UPDATED'}]  {path}")
        elif version is None:
            log(f"  [SKIPPED]  {path}: no readable HEDR")
    log(f"Updated {updated} plugin(s).")
    return updated
