from mergenasty.esp.binary import Record, Subrecord
from mergenasty.esp.merge import _insert_position


def rec(codes):
    return Record(b"ARMO", 0, 0x800, 0, 131, 0, [Subrecord(c, b"") for c in codes])


def run():
    winner = rec([b"EDID", b"FULL", b"MOD2", b"OBTE", b"OBTS", b"STOP"])
    src = rec([b"EDID", b"FULL", b"EITM", b"MOD2", b"OBTE", b"OBTS", b"STOP"])
    assert _insert_position(list(winner.subrecords), b"EITM", [src]) == 2
    om = rec([b"EDID", b"FULL", b"DESC", b"DATA", b"MNAM", b"LNAM"])
    osrc = rec([b"EDID", b"FULL", b"DESC", b"MODL", b"MODT", b"DATA", b"LNAM"])
    out = list(om.subrecords)
    p = _insert_position(out, b"MODL", [osrc])
    assert p == 3
    out[p:p] = [Subrecord(b"MODL", b"")]
    assert _insert_position(out, b"MODT", [osrc]) == 4
    nohit = rec([b"XXXX"])
    assert _insert_position(list(winner.subrecords), b"EITM", [nohit]) == len(winner.subrecords)
    lead = rec([b"EITM", b"MOD2"])
    assert _insert_position(list(winner.subrecords), b"EITM", [lead]) == 2
    print("ALL DELTA ORDER TESTS PASSED")


if __name__ == "__main__":
    run()
