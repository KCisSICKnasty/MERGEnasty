import sys
from mergenasty.esp.formid import OwnRecordAllocator


def check(cond, msg):
    if not cond:
        print("FAIL:", msg)
        sys.exit(1)


def main():
    a = OwnRecordAllocator(start=0x800)
    a.preload({("base", 0x800): 0x800, ("base", 0x802): 0x802, ("base", 0x900): 0x900})
    check(a.assign("x", 1) == 0x901, "default mode continues after the highest preloaded id")

    b = OwnRecordAllocator(start=0x800, fill_free_ids=True)
    b.preload({("base", 0x800): 0x800, ("base", 0x802): 0x802, ("base", 0xFFF): 0xFFF})
    got = [b.assign("x", i) for i in range(3)]
    check(got == [0x801, 0x803, 0x804], f"fill mode reuses gaps first: {[hex(g) for g in got]}")
    check(b.assign("x", 0) == 0x801, "repeat key returns same id")

    c = OwnRecordAllocator(start=0xFFE, fill_free_ids=True)
    c.preload({("base", 0xFFF): 0xFFF, ("base", 0x001): 0x001})
    got = [c.assign("y", i) for i in range(3)]
    check(got == [0xFFE, 0x002, 0x003], f"fill mode wraps to the low range after the ceiling: {[hex(g) for g in got]}")
    check(len(set(got) | {0xFFF, 0x001}) == 5, "no duplicates with preloaded ids")
    check(c.max_assigned == 0xFFF, "max_assigned tracks the highest id")

    d = OwnRecordAllocator(start=0x800, fill_free_ids=True)
    ids = [d.assign("z", i) for i in range(0x800 + 0x7FF)]
    check(len(set(ids)) == len(ids), "no duplicates over the full range")
    check(max(ids) == 0xFFF and min(ids) == 0x001, "full range covered before overflow")
    check(d.assign("z", 99999) == 0x1000, "overflow only after the whole ESL range is used")

    print("ALL FILL FREE IDS TESTS PASSED")


if __name__ == "__main__":
    main()
