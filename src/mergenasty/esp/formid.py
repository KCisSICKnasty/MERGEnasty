"""
FormID <-> master-file resolution helpers.

A FormID is a uint32: the high byte ("index byte") selects which entry in
*this file's own* master list (MAST subrecords on TES4) the low 3 bytes are
relative to. If the index byte equals len(masters) (i.e. one past the last
real master), the record is *owned* by this file itself ("new record").

We resolve every FormID in every source plugin down to a GlobalRef, which
identifies a record by something that stays meaningful once the file's own
identity disappears into the merge:

  - MasterRef(master_filename, local_id)   -- overrides an existing, external
    master (Fallout4.esm, a DLC, another already-installed non-merged ESL/ESP)
  - OwnRef(source_filename, local_id)      -- a record originally *created*
    by one of the plugins being merged. These always need a fresh FormID in
    the merged output, because multiple sources independently picked their
    own low_id values and those ranges collide once combined into one file.

NULL (0x00000000) is preserved as-is (it means "no reference"), never resolved.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Union

MASK_LOW = 0x00FFFFFF


@dataclass(frozen=True)
class MasterRef:
    master: str

    def key(self):
        return ("M", self.master)


@dataclass(frozen=True)
class OwnRef:
    source: str
    local_id: int

    def key(self):
        return ("O", self.source, self.local_id)


GlobalRef = Union[MasterRef, "ResolvedLocal"]


@dataclass(frozen=True)
class ResolvedLocal:
    """A FormID that resolves to (master_or_source, local_id)."""
    origin: str
    local_id: int
    is_own: bool

    def key(self):
        return ("O", self.origin, self.local_id) if self.is_own else ("M", self.origin, self.local_id)


def norm(filename: str) -> str:
    return filename.strip().lower()


def resolve(form_id: int, masters: List[str], self_name: str) -> Optional[ResolvedLocal]:
    """Resolve a FormID as read from a specific source file's own record data.

    masters: that source file's own MAST list (in order).
    self_name: that source file's own filename (used when the index byte
      equals len(masters), i.e. the record belongs to the file itself).

    Returns None for FormID 0 (NULL / no reference).
    """
    if form_id == 0:
        return None
    idx = form_id >> 24
    local_id = form_id & MASK_LOW
    if idx < len(masters):
        return ResolvedLocal(origin=norm(masters[idx]), local_id=local_id, is_own=False)
    elif idx == len(masters):
        return ResolvedLocal(origin=norm(self_name), local_id=local_id, is_own=True)
    else:
        return ResolvedLocal(origin=norm(self_name), local_id=local_id, is_own=True)


class MergedMasterTable:
    """Builds the merged plugin's own master list and remaps external-master
    index bytes from every source file into indices in that shared list."""

    def __init__(self):
        self.masters: List[str] = []
        self._index: Dict[str, int] = {}

    def add(self, master_filename: str) -> int:
        key = norm(master_filename)
        if key not in self._index:
            self._index[key] = len(self.masters)
            self.masters.append(master_filename)
        return self._index[key]

    def index_of(self, master_filename: str) -> Optional[int]:
        return self._index.get(norm(master_filename))

    def encode(self, master_filename: str, local_id: int) -> int:
        idx = self.index_of(master_filename)
        if idx is None:
            raise KeyError(f"{master_filename} is not in the merged master table")
        return (idx << 24) | (local_id & MASK_LOW)


class OwnRecordAllocator:
    """Assigns fresh local_ids (in the merged plugin's own FormID space) to
    every OwnRef (record originally created by one of the sources being
    merged), and remembers the mapping so references can be fixed up."""

    def __init__(self, start: int = 0x800, fill_free_ids: bool = False, ceiling: int = 0xFFF, floor: int = 0x001):
        self._next = start
        self._start = start
        self._map: Dict[tuple, int] = {}
        self.max_assigned = 0
        self._fill_free = fill_free_ids
        self._ceiling = ceiling
        self._floor = floor
        self._claimed: set = set()
        self._cursor = None

    def _free_candidates(self):
        for i in range(self._start, self._ceiling + 1):
            yield i
        for i in range(self._floor, self._start):
            yield i
        i = self._ceiling + 1
        while True:
            yield i
            i += 1

    def _next_free(self) -> int:
        if self._cursor is None:
            self._cursor = self._free_candidates()
        for i in self._cursor:
            if i not in self._claimed:
                return i
        raise RuntimeError("no free local id")

    def assign(self, source_norm: str, old_local_id: int) -> int:
        key = (source_norm, old_local_id)
        if key in self._map:
            return self._map[key]
        if self._fill_free:
            new_id = self._next_free()
            self._claimed.add(new_id)
        else:
            new_id = self._next
            self._next += 1
        self._map[key] = new_id
        if new_id > self.max_assigned:
            self.max_assigned = new_id
        return new_id

    def lookup(self, source_norm: str, old_local_id: int) -> Optional[int]:
        return self._map.get((source_norm, old_local_id))

    def preload(self, mapping: Dict[tuple, int]) -> None:
        """Seeds this allocator with FormID-local-id assignments carried
        over from a previous merge run (see esp/renamemap.py), so a record
        this run has ALREADY seen in an earlier merge of the same source
        set is handed the exact same new local_id again -- keeping any
        already-shipped downstream patch (built against that earlier
        merged output) pointed at the right record after a re-merge, as
        long as nothing about the merge job's external master list changed
        (see renamemap.py's module docstring for the one thing this can't
        paper over: the merged plugin's OWN self-index byte, which depends
        on its total external master count, not on anything a rename map
        tracks).

        Only ever seeds; never overrides an assignment already made this
        run (assign()/lookup() calls always take priority for a key this
        run has already touched), and a preloaded id already claimed by
        something else this run is skipped rather than risking a
        duplicate -- vanishingly unlikely in practice, but checked rather
        than assumed.
        """
        claimed = set(self._map.values())
        for key, new_id in mapping.items():
            if key in self._map:
                continue
            if new_id in claimed:
                continue
            self._map[key] = new_id
            claimed.add(new_id)
            self._claimed.add(new_id)
            if new_id >= self._next:
                self._next = new_id + 1
            if new_id > self.max_assigned:
                self.max_assigned = new_id

    def __len__(self):
        return len(self._map)

    def items(self):
        """Yields (source_norm, old_local_id, new_local_id) for every record
        that was assigned a fresh id -- used to build the fragment-script
        rename map (see merge.py's fragment_rename_map)."""
        for (source_norm, old_local_id), new_local_id in self._map.items():
            yield source_norm, old_local_id, new_local_id
