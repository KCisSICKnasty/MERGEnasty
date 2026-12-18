import struct
import sys

sys.path.insert(0, ".")

from mergenasty.esp.binary import Group, Plugin, Record, Subrecord, save_plugin, load_plugin
from mergenasty.esp.merge import MergeEngine


def header(masters):
    subs = [Subrecord(b"HEDR", struct.pack("<fII", 1.0, 10, 0x800)), Subrecord(b"CNAM", b"t\x00")]
    for m in masters:
        subs += [Subrecord(b"MAST", m.encode() + b"\x00"), Subrecord(b"DATA", struct.pack("<Q", 0))]
    return Record(b"TES4", 0, 0, 0, 0, 0, subs)


def rec(t, fid, subs):
    return Record(t, 0, fid, 0, 131, 0, subs)


def lab(fid):
    return struct.pack("<I", fid)


def source(name, own_quest, vanilla_quest, scene):
    q = rec(b"QUST", own_quest, [Subrecord(b"EDID", (name + "Q\x00").encode())])
    d1 = rec(b"DIAL", own_quest + 1, [Subrecord(b"QNAM", struct.pack("<I", own_quest)), Subrecord(b"TIFC", struct.pack("<I", 9))])
    i1 = rec(b"INFO", own_quest + 2, [Subrecord(b"ENAM", b"\0" * 4)])
    i2 = rec(b"INFO", own_quest + 3, [Subrecord(b"ENAM", b"\0" * 4)])
    d2 = rec(b"DIAL", 0x00012345, [Subrecord(b"QNAM", struct.pack("<I", vanilla_quest)), Subrecord(b"TIFC", struct.pack("<I", 9))])
    i3 = rec(b"INFO", own_quest + 4, [Subrecord(b"ENAM", b"\0" * 4)])
    s = rec(b"SCEN", scene, [Subrecord(b"PNAM", struct.pack("<I", vanilla_quest))])
    tops = [Group(b"QUST", 0, 0, 0, 0, [
        q,
        Group(lab(own_quest), 10, 0, 0, 0, [d1, Group(lab(d1.form_id), 7, 0, 0, 0, [i2, i1])]),
        Group(lab(vanilla_quest), 10, 0, 0, 0, [d2, Group(lab(d2.form_id), 7, 0, 0, 0, [i3]), s]),
    ])]
    return name, Plugin(header=header(["Fallout4.esm"]), masters=["Fallout4.esm"], top_groups=tops, filename=name)


def shape(node, depth=0, out=None):
    out = [] if out is None else out
    for c in node.children:
        if isinstance(c, Group):
            out.append((depth, "G%d" % c.group_type, struct.unpack("<I", c.label)[0] if c.group_type else c.label))
            shape(c, depth + 1, out)
        else:
            out.append((depth, c.type, c.form_id))
    return out


def test_quest_children_stay_nested():
    a = source("A.esp", 0x01000800, 0x00021AD3, 0x01000900)
    b = source("B.esp", 0x01000810, 0x00021AD3, 0x01000910)
    eng = MergeEngine("merged.esp")
    out = eng.merge([a, b])
    labels = [g.label for g in out.top_groups]
    assert b"DIAL" not in labels and b"INFO" not in labels and b"SCEN" not in labels, labels
    qust = [g for g in out.top_groups if g.label == b"QUST"][0]
    sh = shape(qust)
    qgroups = [x for x in sh if x[1] == "G10"]
    assert len(qgroups) == 3, sh
    for g in qust.children:
        if isinstance(g, Group) and g.group_type == 10:
            for i, c in enumerate(g.children):
                if isinstance(c, Record) and c.type == b"DIAL":
                    nxt = g.children[i + 1] if i + 1 < len(g.children) else None
                    assert isinstance(nxt, Group) and nxt.group_type == 7, sh
                    assert struct.unpack("<I", nxt.label)[0] == c.form_id
                    tifc = [s.data for s in c.subrecords if s.code == b"TIFC"][0]
                    assert struct.unpack("<I", tifc)[0] == len(nxt.children)
                    assert all(x.type == b"INFO" for x in nxt.children)
                if isinstance(c, Record):
                    assert c.type in (b"DIAL", b"SCEN"), c.type
    vanilla = [g for g in qust.children if isinstance(g, Group) and struct.unpack("<I", g.label)[0] == 0x00021AD3][0]
    topic = [c for c in vanilla.children if isinstance(c, Group)][0]
    assert len(topic.children) == 2
    blob = save_plugin(out)
    again = load_plugin(blob) if isinstance(blob, (bytes, bytearray)) else None
    if again is not None:
        assert [g.label for g in again.top_groups] == labels


def test_top_groups_in_vanilla_order():
    a = source("A.esp", 0x01000800, 0x00021AD3, 0x01000900)
    out = MergeEngine("merged.esp").merge([a])
    assert [g.label for g in out.top_groups] == [b"QUST"]


if __name__ == "__main__":
    test_quest_children_stay_nested()
    test_top_groups_in_vanilla_order()
    print("ok")
