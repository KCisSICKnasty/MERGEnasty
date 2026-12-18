import sys,os,struct,collections
sys.path.insert(0,sys.argv[1])
from mergenasty.esp import fieldmap as fm
from mergenasty.esp.binary import load_plugin, Group
objs=[]
orig=fm._fix_vmad_object
def spy(data,off,fmt,remap):
    u,a,f=struct.unpack_from('<HhI',data,off) if fmt==2 else (None,None,None)
    if fmt!=2:
        f,a,u=struct.unpack_from('<IhH',data,off)
    objs.append((u,a,f,fmt)); return orig(data,off,fmt,remap)
fm._fix_vmad_object=spy
def walk(g):
    for c in g.children:
        if isinstance(c,Group): yield from walk(c)
        else: yield c
root=sys.argv[2]; tot=collections.Counter(); bad=[]
for dp,dn,fn in os.walk(root):
    for n in fn:
        if not n.lower().endswith(('.esp','.esl','.esm')): continue
        p=os.path.join(dp,n)
        try: pl=load_plugin(open(p,'rb').read(),n)
        except Exception as e: bad.append((p,'load',str(e))); continue
        own=len(pl.masters); recs=list(r for g in pl.top_groups for r in walk(g))
        ids={r.form_id&0xFFFFFF for r in recs if (r.form_id>>24)==own}
        issues=collections.Counter(); ex=[]
        for r in recs:
            v=r.find(b'VMAD')
            if not v: continue
            tot['vmad']+=1; objs.clear()
            try:
                nd,used=fm.fix_vmad_scripts(v,lambda x:x)
                if used<len(v) and r.type==b'QUST': fm.fix_qust_vmad_trailer(v,used,lambda x:x)
            except Exception as e: issues['parse_error']+=1; continue
            for u,a,f,fmt in objs:
                tot['obj']+=1
                if fmt!=2: issues['fmt1']+=1
                if f==0: continue
                k=[]
                if u: k.append('unused!=0')
                if a< -1 or a>500: k.append('alias_odd')
                idx=f>>24
                if idx>own: k.append('bad_index')
                elif idx==own and (f&0xFFFFFF) not in ids: k.append('self_missing')
                for x in k:
                    issues[x]+=1
                    if len(ex)<4: ex.append('%s %08X -> %08X u=%d a=%d %s'%(r.type.decode(),r.form_id,f,u,a,x))
        if issues: bad.append((os.path.relpath(p,root),dict(issues),ex))
print(dict(tot)); print("plugins with issues:",len(bad))
for b in bad[:60]: print(b)
