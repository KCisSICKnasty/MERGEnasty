import struct
import sys
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, sys.argv[1])

from mergenasty.esp.binary import load_plugin
from mergenasty.esp import xeditschema, fieldmap

DATA = Path(sys.argv[2])
NAMES = sys.argv[3:] or ["Fallout4.esm", "DLCRobot.esm", "DLCworkshop01.esm", "DLCCoast.esm",
                         "DLCworkshop02.esm", "DLCworkshop03.esm", "DLCNukaWorld.esm"]

plugins = {}
owned = {}


def get(name):
    k = name.lower()
    if k not in plugins:
        p = load_plugin((DATA / name).read_bytes(), filename=name)
        plugins[k] = p
        own = len(p.masters)
        owned[k] = {r.form_id & 0xFFFFFF for r in p.iter_records() if (r.form_id >> 24) == own}
    return plugins[k]


@lru_cache(maxsize=None)
def resolves(plugin_name, name, val):
    idx, local = val >> 24, val & 0xFFFFFF
    plugin = get(plugin_name)
    chain = [m for m in plugin.masters] + [name]
    if idx >= len(chain):
        return False
    owner = chain[idx].lower()
    if owner not in owned:
        get(chain[idx])
    return local in owned[owner]


@lru_cache(maxsize=250000)
def offsets(rtype, code, data):
    return xeditschema.formid_offsets(rtype, code, data)


stats = defaultdict(lambda: [0, 0, 0, 0, 0, 0])
for name in NAMES:
    p = get(name)
    for r in p.iter_records():
        for s in r.subrecords:
            res = offsets(r.type, s.code, s.data)
            key = (r.type.decode("latin1"), s.code.decode("latin1"))
            st = stats[key]
            if xeditschema.layouts(r.type, s.code) is None:
                continue
            if res is None:
                st[1] += 1
                continue
            st[0] += 1
            cert, cand = res
            for o in cert:
                (v,) = struct.unpack_from("<I", s.data, o)
                if v == 0:
                    st[2] += 1
                elif resolves(name, name, v):
                    st[3] += 1
                else:
                    st[4] += 1
            st[5] += len(cand)

tot = [sum(v[i] for v in stats.values()) for i in range(6)]
print("parsed", tot[0], "failed", tot[1], "fid null", tot[2], "fid ok", tot[3], "fid bad", tot[4], "cand", tot[5])
print("worst parse failures:")
for k, v in sorted(stats.items(), key=lambda kv: -kv[1][1])[:30]:
    if v[1]:
        print(" ", k, "parsed", v[0], "failed", v[1])
print("worst unresolved certain FormIDs:")
for k, v in sorted(stats.items(), key=lambda kv: -kv[1][4])[:30]:
    if v[4]:
        print(" ", k, "ok", v[3], "bad", v[4], "null", v[2])
