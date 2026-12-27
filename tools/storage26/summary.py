import os,json,hashlib
from pathlib import Path
d=Path(os.environ['RUNNER_TEMP'])/'abi26'
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
r=dict(commit=os.environ['GITHUB_SHA'],record=digest(d/'IOPlatformExpert.cpo.json'),object=digest(d/'ref.o'),command=digest(d/'command.json'),passed=False,hardware_verified=False,pure_signatures_verified=False)
layout=d/'layout.json'
if layout.is_file():
    data=json.loads(layout.read_bytes())
    numbers={'section','table_offset','first_offset','legacy_end','symbol_end','span','trailing_bytes','contiguous','decoded','missing_count','unsupported_count','duplicate_sites','unaligned','expected','pure_virtual'}
    if set(data)!=numbers|{'missing_first','unsupported_first'}:raise ValueError('fields')
    if not all(type(data[k])==int and 0<=data[k]<2**63 for k in numbers):raise ValueError('numeric report')
    for k in ('missing_first','unsupported_first'):
        if not isinstance(data[k],list) or len(data[k])>24 or not all(type(v)==int and 0<=v<65536 for v in data[k]):raise ValueError('indices')
    r['layout']=data
f=d/'result.json' 
if f.is_file():
    a=json.loads(f.read_bytes())
    if not (len(a['methods'])==190 and a['sizes']=={'IOService':136,'IOBlockStorageDevice':144} and r['record']==a['record_sha256'] and r['object']==a['object_sha256'] and r['object'] and r['record']):raise ValueError('evidence mismatch')
    r.update(passed=True,slots=190,sizes=a['sizes'])
text=json.dumps(r,indent=2)
Path('abi26-report.json').write_text(text)
print('### 20F66 reference only\n\n    '+text.replace('\n','\n    '))
