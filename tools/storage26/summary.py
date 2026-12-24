import os,json,hashlib
from pathlib import Path
d=Path(os.environ['RUNNER_TEMP'])/'abi26'
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
r=dict(commit=os.environ['GITHUB_SHA'],record=digest(d/'IOPlatformExpert.cpo.json'),object=digest(d/'ref.o'),command=digest(d/'command.json'),passed=False,hardware_verified=False,pure_signatures_verified=False)
f=d/'result.json'
if f.is_file():
    a=json.loads(f.read_bytes())
    if not (len(a['methods'])==190 and a['sizes']=={'IOService':136,'IOBlockStorageDevice':144} and r['record']==a['record_sha256'] and r['object']==a['object_sha256'] and r['object'] and r['record']):raise ValueError('evidence mismatch')
    r.update(passed=True,slots=190,sizes=a['sizes'])
text=json.dumps(r,indent=2)
Path('abi26-report.json').write_text(text)
print('### 20F66 reference only\n\n    '+text.replace('\n','\n    '))
