"""
Optional baseline-master lookup, used only for delta (3-way, subrecord-level)
merging of conflicting overrides -- see MergeEngine._delta_merge_record in
merge.py for the algorithm itself.

Without this, MERGEnasty's conflict resolution is exactly what it always
was: when more than one merged source overrides the same external-master
record and their versions differ, the last-listed source's whole record
wins and the others' edits to that record are disclosed as overridden, but
discarded. That's simple and safe, but if two sources changed *different*
fields of the same record (one retunes a weapon's damage, another its
display name), only one edit survives.

A true field-level merge needs to know what the record looked like *before*
any of the sources touched it, so it can tell which specific subrecords
each source actually changed. That "before" version is the record as
defined by its owning master file (Fallout4.esm, a DLC .esm, or any other
already-installed plugin a source overrides) -- something MERGEnasty has
never needed to read before, since it only ever loaded the mods actually
being merged.

This lookup is READ-ONLY: it never contributes records to the merge, and a
master file located here is never treated as a merge source. It only
answers "what did this record look like at its origin?" If a master can't
be found or the record isn't in it, callers fall back to the original
last-source-wins behavior for that one record -- never guess a baseline.
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional

from .binary import Plugin, PluginParseError, Record, load_plugin
from .formid import MASK_LOW, norm


class MasterLookup:
    def __init__(self, search_folders: Optional[List[str]]):
        self._search_folders = [f for f in (search_folders or []) if f]
        self._plugin_cache: Dict[str, Optional[Plugin]] = {}
        self._record_index_cache: Dict[str, Dict[int, Record]] = {}

    def _find_path(self, master_filename: str) -> Optional[str]:
        key = norm(master_filename)
        for folder in self._search_folders:
            try:
                entries = os.listdir(folder)
            except OSError:
                continue
            for fn in entries:
                if norm(fn) == key:
                    full = os.path.join(folder, fn)
                    if os.path.isfile(full):
                        return full
        return None

    def _load(self, master_filename: str) -> Optional[Plugin]:
        key = norm(master_filename)
        if key in self._plugin_cache:
            return self._plugin_cache[key]
        plugin = None
        path = self._find_path(master_filename)
        if path is not None:
            try:
                with open(path, "rb") as fh:
                    data = fh.read()
                plugin = load_plugin(data, filename=os.path.basename(path))
            except (PluginParseError, OSError):
                plugin = None
        self._plugin_cache[key] = plugin
        return plugin

    def get_owning_plugin(self, master_filename: str) -> Optional[Plugin]:
        """The loaded master Plugin itself (cached) -- needed alongside a
        baseline Record so callers can resolve that record's own FormID-
        bearing fields (e.g. a CTDA reference) using the master's own
        masters list, the same way any other source's records are."""
        return self._load(master_filename)

    def get_baseline(self, master_filename: str, local_id: int) -> Optional[Record]:
        """Returns that master file's OWN definition of the record at
        `local_id` (in its own FormID space), or None if the master
        couldn't be found/parsed, or doesn't itself define that record
        (e.g. local_id belongs to one of ITS masters, not to this file)."""
        key = norm(master_filename)
        if key not in self._record_index_cache:
            plugin = self._load(master_filename)
            index: Dict[int, Record] = {}
            if plugin is not None:
                self_idx = len(plugin.masters)
                for rec in plugin.iter_records():
                    if (rec.form_id >> 24) == self_idx:
                        index[rec.form_id & MASK_LOW] = rec
            self._record_index_cache[key] = index
        return self._record_index_cache[key].get(local_id)
