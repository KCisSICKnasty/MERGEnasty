"""
Loads the two bundled TrueType fonts (the base game's own VCR OSD Mono --
used by Fallout for Pip-Boy/terminal text -- for general UI text, and the
user-supplied Kc_numbies font for numeric displays) as private, process-only
fonts on Windows, and reports back the actual font-family name found inside
each file so Tkinter can reference them correctly.

Falls back cleanly (returns None for a family) if anything goes wrong --
the GUI always still works with a system default font, it just won't have
the themed look.
"""
from __future__ import annotations

import ctypes
import os
import struct
import sys
from typing import Optional

from . import paths

ASSETS_DIR = os.path.join(paths.assets_dir(), "fonts")
UI_FONT_FILE = os.path.join(ASSETS_DIR, "VCR_OSD_MONO_1.001.ttf")
NUMBER_FONT_FILE = os.path.join(ASSETS_DIR, "Kc_numbies-Regular.ttf")

FR_PRIVATE = 0x10
FR_NOT_ENUM = 0x20


def _read_family_name(path: str) -> Optional[str]:
    try:
        with open(path, "rb") as f:
            data = f.read()
        num_tables = struct.unpack_from(">H", data, 4)[0]
        name_table_offset = None
        for i in range(num_tables):
            rec_off = 12 + i * 16
            tag = data[rec_off:rec_off + 4]
            if tag == b"name":
                name_table_offset = struct.unpack_from(">I", data, rec_off + 8)[0]
                break
        if name_table_offset is None:
            return None
        count, string_offset = struct.unpack_from(">HH", data, name_table_offset + 2)
        storage = name_table_offset + string_offset
        best = None
        for i in range(count):
            rec_off = name_table_offset + 6 + i * 12
            platform_id, encoding_id, language_id, name_id, length, offset = struct.unpack_from(
                ">HHHHHH", data, rec_off
            )
            if name_id != 1:
                continue
            raw = data[storage + offset: storage + offset + length]
            try:
                if platform_id == 3:
                    text = raw.decode("utf-16-be")
                else:
                    text = raw.decode("latin-1")
            except UnicodeDecodeError:
                continue
            if platform_id == 3 and language_id == 0x0409:
                return text
            if best is None:
                best = text
        return best
    except (OSError, struct.error, IndexError):
        return None


def load_private_font(path: str) -> Optional[str]:
    """Registers `path` as a private font for this process (Windows only)
    and returns the family name to use with it, or None if unavailable."""
    family = _read_family_name(path)
    if family is None:
        return None
    if sys.platform != "win32":
        return None
    try:
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        added = gdi32.AddFontResourceExW(str(path), FR_PRIVATE, 0)
        if added == 0:
            return None
        return family
    except OSError:
        return None


def load_ui_fonts():
    """Returns (ui_family_or_None, number_family_or_None)."""
    ui = load_private_font(UI_FONT_FILE) if os.path.exists(UI_FONT_FILE) else None
    num = load_private_font(NUMBER_FONT_FILE) if os.path.exists(NUMBER_FONT_FILE) else None
    return ui, num
