import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mergenasty import formids


def test_allocate_full_esl_range():
    tracker = formids.FormIdTracker()
    slots = tracker.allocate_esl_slots(formids.ESL_CAPACITY)
    assert slots[0] == formids.ESL_MIN
    assert slots[-1] == formids.ESL_MAX
    assert len(set(slots)) == formids.ESL_CAPACITY
    assert tracker.capacity_remaining() == 0
    try:
        tracker.allocate_esl_slot()
    except formids.EslRangeExhaustedError:
        pass
    else:
        raise AssertionError("the 2049th ESL slot must be rejected")


def test_scattered_occupancy_is_collision_free():
    tracker = formids.FormIdTracker([0x800, 0x801, 0x900, 0xFFF])
    first = tracker.allocate_esl_slots(5)
    second = tracker.allocate_esl_slots(5)
    assert first == [0x802, 0x803, 0x804, 0x805, 0x806]
    assert second == [0x807, 0x808, 0x809, 0x80A, 0x80B]
    for slot in first + second:
        assert tracker.is_used(slot)
    assert tracker.is_used(0x900)
    assert tracker.allocate_esl_slot() == 0x80C


def test_range_merging_and_membership():
    tracker = formids.FormIdTracker()
    tracker.mark_range(0x100, 0x1FF)
    tracker.mark_range(0x200, 0x2FF)
    assert tracker.ranges() == [formids.FormIdRange(0x100, 0x2FF)]
    assert tracker.is_used(0x100) and tracker.is_used(0x2FF)
    assert not tracker.is_used(0x0FF) and not tracker.is_used(0x300)
    tracker.mark_range(0x50, 0x300)
    assert tracker.ranges() == [formids.FormIdRange(0x50, 0x300)]


def test_bounds_and_validation_summary():
    tracker = formids.FormIdTracker()
    summary = tracker.summary([0x800, 0x801, 0x1000])
    assert summary.new_record_count == 3
    assert summary.min_new_formid == 0x800
    assert summary.max_new_formid == 0x1000
    assert summary.out_of_bounds_formids == (0x1000,)
    assert summary.eligible is False
    payload = summary.as_validation(True, False)
    assert payload["out_of_bounds_formids"] == ["0x00001000"]
    assert payload["flag_applied"] is False
    clean = tracker.summary([0x800, 0x801]).as_validation(True, True)
    assert clean["eligible"] is True
    assert clean["out_of_bounds_formids"] == []


def test_exhaustion_message_and_negative_guard():
    tracker = formids.FormIdTracker()
    tracker.mark_range(formids.ESL_MIN, formids.ESL_MAX)
    try:
        tracker.allocate_esl_slots(1)
    except formids.EslRangeExhaustedError as exc:
        assert "exhausted" in str(exc)
    else:
        raise AssertionError("expected exhaustion")
    try:
        tracker.mark_range(5, 4)
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError for reversed range")


def test_range_export_is_sorted_and_compact():
    tracker = formids.FormIdTracker([0x10, 0x11, 0x20])
    rows = tracker.export_ranges()
    assert rows == [
        {"start": "0x00000010", "end": "0x00000011", "count": 2},
        {"start": "0x00000020", "end": "0x00000020", "count": 1},
    ]


def main():
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print("ok", test.__name__)
    print("ALL FORMID TESTS PASSED", len(tests))


if __name__ == "__main__":
    main()
