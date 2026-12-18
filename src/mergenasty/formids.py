"""
Interval-based FormID occupancy tracker for MERGEnasty.

Occupancy is stored as a sorted list of disjoint inclusive ranges instead of a
Python set or a 4 GiB bitmap, so a load order with a few million used FormIDs
still costs kilobytes. Marking merges adjacent ranges, membership is a binary
search, and ESL slot allocation always returns the lowest free address inside
0x00000800-0x00000FFF in a deterministic order.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

ESL_MIN = 0x00000800
ESL_MAX = 0x00000FFF
ESL_CAPACITY = ESL_MAX - ESL_MIN + 1
FORMID_MAX = 0xFFFFFFFF
FORMID_MIN = 0x00000000


class EslRangeExhaustedError(ValueError):
    pass


@dataclass(frozen=True, order=True)
class FormIdRange:
    start: int
    end: int

    @property
    def length(self) -> int:
        return self.end - self.start + 1


@dataclass(frozen=True)
class EslSummary:
    new_record_count: int
    min_new_formid: int
    max_new_formid: int
    out_of_bounds_formids: Tuple[int, ...]
    eligible: bool
    capacity_remaining: int

    def as_validation(self, flag_requested: bool, flag_applied: bool,
                      xedit_error_count: int = 0) -> Dict:
        return {
            "flag_requested": bool(flag_requested),
            "flag_applied": bool(flag_applied),
            "eligible": bool(self.eligible),
            "min_new_formid": _hex(self.min_new_formid),
            "max_new_formid": _hex(self.max_new_formid),
            "new_record_count": int(self.new_record_count),
            "out_of_bounds_formids": [_hex(value) for value in self.out_of_bounds_formids],
            "xedit_error_count": int(xedit_error_count),
        }


def _hex(value: int) -> str:
    return "0x%08X" % (value & FORMID_MAX)


def in_esl_range(formid: int) -> bool:
    return ESL_MIN <= formid <= ESL_MAX


class FormIdTracker:
    def __init__(self, initial: Iterable[int] = ()) -> None:
        self._starts: List[int] = []
        self._ends: List[int] = []
        self._count = 0
        if initial:
            self.mark_many(initial)

    def __len__(self) -> int:
        return self._count

    def __contains__(self, formid: object) -> bool:
        return isinstance(formid, int) and self.is_used(formid)

    @property
    def used_count(self) -> int:
        return self._count

    def ranges(self) -> List[FormIdRange]:
        return [FormIdRange(start, end) for start, end in zip(self._starts, self._ends)]

    def is_used(self, formid: int) -> bool:
        index = bisect.bisect_right(self._starts, formid) - 1
        return index >= 0 and formid <= self._ends[index]

    def mark(self, formid: int) -> None:
        self.mark_range(formid, formid)

    def mark_many(self, formids: Iterable[int]) -> None:
        for formid in formids:
            self.mark(int(formid))

    def mark_range(self, start: int, end: int) -> None:
        start = int(start)
        end = int(end)
        if start > end:
            raise ValueError("start must not exceed end")
        if start < FORMID_MIN or end > FORMID_MAX:
            raise ValueError("FormID outside 0x00000000-0xFFFFFFFF")
        index = bisect.bisect_left(self._starts, start)
        low = index
        while low > 0 and self._ends[low - 1] + 1 >= start:
            low -= 1
            start = min(start, self._starts[low])
            end = max(end, self._ends[low])
        high = index
        while high < len(self._starts) and self._starts[high] <= end + 1:
            end = max(end, self._ends[high])
            high += 1
        replaced = 0
        for position in range(low, high):
            replaced += self._ends[position] - self._starts[position] + 1
        self._starts[low:high] = [start]
        self._ends[low:high] = [end]
        self._count += (end - start + 1) - replaced

    def next_free(self, start: int = FORMID_MIN, end: int = FORMID_MAX) -> Optional[int]:
        cursor = max(FORMID_MIN, int(start))
        limit = min(FORMID_MAX, int(end))
        index = bisect.bisect_right(self._starts, cursor) - 1
        if index >= 0 and cursor <= self._ends[index]:
            cursor = self._ends[index] + 1
            index += 1
        else:
            index += 1
        while index < len(self._starts) and self._starts[index] <= cursor:
            cursor = self._ends[index] + 1
            index += 1
        return cursor if cursor <= limit else None

    def allocate_esl_slot(self) -> int:
        slot = self.next_free(ESL_MIN, ESL_MAX)
        if slot is None:
            raise EslRangeExhaustedError(
                "ESL FormID space 0x00000800-0x00000FFF is exhausted")
        self.mark(slot)
        return slot

    def allocate_esl_slots(self, count: int) -> List[int]:
        count = int(count)
        if count < 0:
            raise ValueError("count must be non-negative")
        free = self.free_in_esl()
        if len(free) < count:
            raise EslRangeExhaustedError(
                "ESL FormID space 0x00000800-0x00000FFF is exhausted "
                "(%d requested, %d free)" % (count, len(free)))
        slots = free[:count]
        self.mark_many(slots)
        return slots

    def free_in_esl(self) -> List[int]:
        free: List[int] = []
        cursor = ESL_MIN
        for start, end in zip(self._starts, self._ends):
            if end < ESL_MIN or start > ESL_MAX:
                continue
            while cursor < start and cursor <= ESL_MAX:
                free.append(cursor)
                cursor += 1
            cursor = max(cursor, end + 1)
        while cursor <= ESL_MAX:
            free.append(cursor)
            cursor += 1
        return free

    def capacity_remaining(self) -> int:
        return len(self.free_in_esl())

    def summary(self, new_formids: Iterable[int]) -> EslSummary:
        values = sorted({int(value) & FORMID_MAX for value in new_formids})
        out_of_bounds = tuple(value for value in values if not in_esl_range(value))
        minimum = values[0] if values else 0
        maximum = values[-1] if values else 0
        eligible = len(values) <= ESL_CAPACITY and not out_of_bounds
        return EslSummary(
            new_record_count=len(values),
            min_new_formid=minimum,
            max_new_formid=maximum,
            out_of_bounds_formids=out_of_bounds,
            eligible=eligible,
            capacity_remaining=self.capacity_remaining(),
        )

    def export_ranges(self, limit: int = 0) -> List[Dict]:
        items = [{"start": _hex(item.start), "end": _hex(item.end), "count": item.length}
                 for item in self.ranges()]
        if limit and len(items) > limit:
            return items[:limit]
        return items
