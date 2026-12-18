import argparse,csv,hashlib,json,sys
from collections import Counter
from pathlib import Path
from .esp.binary import load_plugin
author='kcissicknasty'
def audit(path):
 raw=path.read_bytes()
 plugin=load_plugin(raw,path.name)
 index=len(plugin.masters)
 ids=[]
 problems=[]
 own=[]
 cells=0
 for record in plugin.iter_records():
  value=record.form_id
  ids.append(value)
  if value>>24>index:problems.append(f'unknown master {value:08X}')
  if value>>24==index:
   own.append(value&0xffffff)
   cells+=record.type==b'CELL'
 for n,c in Counter(ids).items():
  if c>1:problems.append(f'duplicate {n:08X}')
 if len(set(x.casefold() for x in plugin.masters))!=index:problems.append('duplicate masters')
 light=bool(plugin.flags&0x200)
 bad=[f'{n:06X}' for n in own if not 0x800<=n<=0xfff]
 if light and (bad or len(own)>2048):problems.append('outside compact range')
 if path.suffix.lower()=='.esl' and not light:problems.append('unflagged ESL')
 eligible=not bad and len(own)<=2048 and not cells and not problems
 if eligible and not light:problems.append('eligible but unflagged')
 return dict(plugin=path.name,sha256=hashlib.sha256(raw).hexdigest(),light=light,eligible=eligible,own=len(own),cells=cells,masters=plugin.masters,minimum=min(own,default=None),maximum=max(own,default=None),outside=bad,violations=problems)
def main(argv=None):
 parser=argparse.ArgumentParser()
 parser.add_argument('files',type=Path,nargs='+')
 parser.add_argument('--out',type=Path,required=True)
 parser.add_argument('--data',type=Path,action='append',default=[])
 a=parser.parse_args(argv)
 rows=[]
 names=Counter(p.name.lower() for p in a.files)
 for path in sorted(a.files,key=lambda p:str(p).casefold()):
  try:
   r=audit(path)
   if names[path.name.lower()]>1:r['violations'].append('duplicate plugin name')
   for m in r['masters']:
    if a.data and not any((d/m).is_file() for d in a.data):r['violations'].append('missing '+m)
  except Exception as exc:r=dict(plugin=str(path),violations=[str(exc)])
  rows.append(r)
 a.out.mkdir(exist_ok=True,parents=True)
 (a.out/'bounds.json').write_text(json.dumps(rows,indent=2,sort_keys=True)+'\n',encoding='utf8')
 with (a.out/'bounds.csv').open('w',encoding='utf8',newline='') as f:
  w=csv.DictWriter(f,fieldnames=sorted(set().union(*(r.keys() for r in rows))))
  w.writeheader()
  w.writerows(rows)
 failures=sum(bool(r['violations']) for r in rows)
 print(len(rows),'plugins',failures,'violations')
 return int(failures>0)
if __name__=='__main__':sys.exit(main())
