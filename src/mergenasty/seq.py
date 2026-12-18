"""
SEQ (sequence) file generation.

Fallout 4 needs a Data\\seq\\<PluginName>.seq file listing the FormIDs of
every "Start Game Enabled" quest a plugin defines, so the engine correctly
starts those quests on a fresh game. The Creation Kit generates this file
automatically whenever it compiles a plugin with such a quest in it; a merge
tool building a plugin outside the CK has to produce the same file by hand,
or those quests can silently fail to ever start on a new game.

Verified against matortheeternal/merge-plugins' CreateSEQFile procedure
(mpMerge.pas), which every merged plugin from that tool (and zMerge/zEdit,
which forked it) has relied on for years. Format: no header at all -- just
the FormIDs, each written as a raw little-endian uint32, back to back.

QUST's DNAM ("General") subrecord starts with a single Flags byte; bit 0x01
is "Start Game Enabled" (Skyrim and Fallout 4 share this layout).
"""
from __future__ import annotations

import struct
from typing import Optional

from .esp.binary import Plugin

_START_GAME_ENABLED = 0x01


def build_seq_bytes(plugin: Plugin) -> Optional[bytes]:
    """Returns the raw .seq file bytes for `plugin`, or None if it defines
    no Start Game Enabled quests (no file should be written in that case)."""
    form_ids = []
    for rec in plugin.iter_records():
        if rec.type != b"QUST":
            continue
        dnam = rec.find(b"DNAM")
        if not dnam:
            continue
        flags = dnam[0]
        if flags & _START_GAME_ENABLED:
            form_ids.append(rec.form_id)
    if not form_ids:
        return None
    return b"".join(struct.pack("<I", f) for f in form_ids)
