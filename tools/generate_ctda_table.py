import hashlib
import json
import re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
source=ROOT/'Working Notes/xEdit Automation/reference/wbDefinitionsFO4.pas'
text=source.read_text();start=text.index('wbConditionFunctions : array[0..478]');end=text.index('\n  );',start);block=text[start:end]
table={}
for match in re.finditer(r'\(Index:\s*(\d+);[^\n]*\)',block,re.I):
    index=int(match.group(1));params=['ptnone']*3
    for param in re.finditer(r'ParamType([123])\s*:\s*(pt\w+)',match.group(),re.I):params[int(param.group(1))-1]=param.group(2).lower()
    if index in table:raise ValueError('Duplicate function')
    table[index]=params
if len(table)!=479 or table[74]!=['ptglobal','ptnone','ptnone'] or table[59][:2]!=['ptquest','ptqueststage']:raise ValueError('Unexpected primary table')
path=ROOT/'MERGEnasty/src/mergenasty/esp/fo4_ctda_functions.json'
backup=ROOT/'Working Notes/xEdit Automation/reference/fo4_ctda_functions-before-symbolic-fix.json'
if not backup.exists():backup.write_bytes(path.read_bytes())
path.write_text(json.dumps(table,sort_keys=True,separators=(',',':'))+'\n')
receipt={'source':str(source),'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'output':str(path),'output_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'function_count':len(table),'parameter_namespace':'Symbolic lower-case names from the same primary xEdit table; no numeric enum mixing','case_insensitive':True}
(ROOT/'Working Notes/xEdit Automation/ctda-table-generation.json').write_text(json.dumps(receipt,indent=2)+'\n')
print(json.dumps(receipt))
