import sys,re,struct
sys.path.insert(0,sys.argv[1])
from mergenasty.esp.binary import load_plugin, Record, Group
from mergenasty.ba2.archive import read_archive
esp=load_plugin(open(sys.argv[2],'rb').read(),"necessity.esp")
files=read_archive(open(sys.argv[3],'rb').read())
pex={}
for f in files:
    n=f.name.replace('\\','/').lower()
    if n.endswith('.pex') and n.startswith('scripts/'):
        key=n[len('scripts/'):-4].replace('/',':')
        d=f.data
        o=16; names=[]
        for _ in range(3):
            l,=struct.unpack_from('<H',d,o); names.append(d[o+2:o+2+l].decode('latin1')); o+=2+l
        pex[key]=names[0]
def walk(g):
    for c in g.children:
        if isinstance(c,Group): yield from walk(c)
        else: yield c
refs={}
for g in esp.top_groups:
    for r in walk(g):
        v=r.find(b'VMAD')
        if not v: continue
        for m in re.finditer(rb'([\x01-\xff])\x00([A-Za-z0-9_:]+)', v):
            l=m.group(1)[0]; s=m.group(2)
            if len(s)>=l:
                name=s[:l].decode().lower()
                if 'fragments:' not in name and not re.match(r'(qf|tif|pf|sf|prkf|term)_',name): continue
                refs.setdefault(name,set()).add((r.type.decode(),r.form_id))
print("fragment pex in BA2:",len([k for k in pex if 'fragments' in k]),"vmad fragment names:",len(refs))
missing=[(n,sorted(v)[:3]) for n,v in refs.items() if n not in pex]
print('all refs:',{n:sorted('%s %08X'%(t,f) for t,f in v) for n,v in refs.items()})
print("VMAD names with no pex:",len(missing))
for n,v in sorted(missing)[:40]: print("  ",n,[(t,'%08X'%f) for t,f in v])
orph=[k for k in pex if 'fragments' in k and k not in refs]
print("fragment pex nobody references:",len(orph))
for k in sorted(orph)[:40]: print("  ",k,"(src",pex[k],")")
