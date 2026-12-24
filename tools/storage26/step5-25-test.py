from pathlib import Path
import runpy,json,struct
here=Path(__file__).resolve().parent
m=runpy.run_path(str(here/'step5-25.py'))
rows=m['rows'];load=m['load']
assert load('step5-23-names.json')['kernel']==m['layout']['kernel']
assert len(m['order']['header_hash'])==64
assert [i for i,r in enumerate(rows) if r['kind']=='owned' and i<168]==m['layout']['overrides']
methods=[r['names'][0] if r['names'] else '__ZN20IOBlockStorageDevice4testEv' for r in rows]
for s in m['order']['methods']:
    if not s['pure']:methods[s['slot']]='__ZN20IOBlockStorageDevice'+str(len(s['method']))+s['method']+'Ev'
m['compare'](methods)
tests=['baseline','synthetic slot list']
def reject(title,func,arg):
    try:func(arg)
    except ValueError:tests.append(title);return
    raise AssertionError(title)
for i in (2,7,168,189):
    wrong=methods.copy();wrong[i]='_bad';reject('reject slot '+str(i),m['compare'],wrong)
reject('reject truncated',m['compare'],methods[:-1])
reject('reject iOS17 object header',m['parse'],struct.pack('<8I4I',0xfeedfacf,0x100000c,0,1,1,16,0,0,0x32,16,2,0x110000))
rec=dict(file='IOPlatformExpert.cpp',arguments=['clang++','-c','-o','old.o','-MD','-MF','old.d','-MJ','old.json','-target','arm64-apple-ios16.5','IOPlatformExpert.cpp'])
cmd=m['command'](rec,here,here,here)
assert not set(cmd).intersection({'old.o','old.d','old.json','IOPlatformExpert.cpp'}) and 'arm64-apple-ios16.5' in cmd and cmd.count('-o')==1
tests.append('isolated compile output')
print(json.dumps(dict(passed=tests,actual_reference_compiled=False),indent=2))
