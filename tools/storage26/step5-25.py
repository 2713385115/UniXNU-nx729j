"""Run inside the trusted macOS build workspace after the native 20F66 kernel build."""
import sys, re, json, shutil, hashlib, struct, subprocess, platform
from pathlib import Path
base=Path(__file__).resolve().parent
def load(n):return json.loads((base/n).read_bytes())
def need(ok,reason):
    if not ok:raise ValueError(reason)
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def run(*cmd):return subprocess.check_output(cmd,text=True).strip()
rows=load('step5-23-names.json')['rows']
layout=load('step5-24.json')
order=load('step5-24-order.json')
def compare(methods):
    need(len(methods)==len(rows)==190,'slot count')
    for j,(m,row) in enumerate(zip(methods,rows)):
        need(j==row['slot'],'slot index')
        if row['kind']!='owned':need(m in row['names'],'shared mismatch '+str(j))
        else:need('20IOBlockStorageDevice' in m,'owner mismatch '+str(j))
    for spec in order['methods']:
        j=spec['slot'];name=spec['method']
        need(methods[j]=='___cxa_pure_virtual' if spec['pure'] else str(len(name))+name in methods[j],'method '+str(j))
def command(record,src,out,tree):
    args=record['arguments']
    need(args.count(record['file'])==1 and '-c' in args and args.count('-o')==1,'not one compile')
    need(Path(record['file']).name=='IOPlatformExpert.cpp','wrong TU')
    cmd=[args[0],'-I',str(out/'include')];i=1
    while i<len(args):
        a=args[i];i+=1
        if a in ('-o','-MF','-MJ','-MT','-MQ','-serialize-diagnostics'):i+=1;continue
        if a in ('-MD','-MMD','-MP'):continue
        need(not a.startswith(('@','-fplugin','-load','-save-temps')),'unexpected input')
        cmd.append(str(src/'IOBlockStorageDevice.cpp') if a==record['file'] else a)
    cmd+=['-I',str(tree/'.cache/xnu-work/osfmk'),'-g','-o',str(out/'ref.o')]
    return cmd
def parse(obj,diag=None):
    magic,cpu,sub,kind,count=struct.unpack_from('<5I',obj)
    need((magic,cpu,sub,kind)==(0xfeedfacf,0x100000c,0,1),'not ordinary ARM64 object')
    p=32;sections=[];version=None;sym=None
    for _ in range(count):
        c,n=struct.unpack_from('<II',obj,p)
        need(n>=8 and p+n<=len(obj),'command bounds')
        if c==2:sym=struct.unpack_from('<4I',obj,p+8)
        if c==0x32:version=struct.unpack_from('<II',obj,p+8)
        if c==25:
            for i in range(struct.unpack_from('<I',obj,p+64)[0]):
                s=p+72+80*i
                sections.append((*struct.unpack_from('<QQ',obj,s+32),*struct.unpack_from('<II',obj,s+56)))
        p+=n
    need(version==(2,0x100500),'not iOS 16.5 deployment: '+repr(version))
    so,n,st,length=sym;symbols=[]
    for i in range(n):
        ix,k,sec,desc,v=struct.unpack_from('<IBBHQ',obj,so+16*i)
        symbols.append((obj[st+ix:obj.index(b'\0',st+ix,st+length)].decode(),v,sec,k))
    [(v,sec)]=[(v,sec) for name,v,sec,k in symbols if name=='__ZTV20IOBlockStorageDevice']
    need(sec>0,'missing vtable section')
    start,size,ro,num=sections[sec-1];slots={}
    need(start<=v and v+16<=start+size and ro+8*num<=len(obj),'vtable bounds')
    raw_end=min([addr for _,addr,s,k in symbols if s==sec and addr>v]+[start+size])
    end=min([addr for _,addr,s,k in symbols if s==sec and addr>v and k&0xee==14]+[start+size])
    first=v+16
    need(0<=end-first<=8*65536,'invalid table span')
    seen={};dups=[]
    for j in range(num):
        a,w=struct.unpack_from('<II',obj,ro+8*j)
        site=start+a
        if not first<=site<end:continue
        seen.setdefault(site,[]).append(w>>24)
        if site in slots:dups.append((site-first)//8)
        if w>>24==14:
            need((w&0xffffff)<len(symbols),'relocation index')
            slots[site]=symbols[w&0xffffff][0]
    span=(end-first)//8
    missing=[i for i in range(span) if first+8*i not in slots]
    prefix=missing[0] if missing else span
    unsupported=[i for i in missing if first+8*i in seen]
    duplicate=sum(len(a)>1 for a in seen.values())
    info=dict(section=sec,table_offset=v-start,first_offset=first-start,legacy_end=raw_end-start,
              symbol_end=end-start,span=span,trailing_bytes=(end-first)%8,contiguous=prefix,
              decoded=span-len(missing),missing_count=len(missing),missing_first=missing[:24],
              unsupported_count=len(unsupported),unsupported_first=unsupported[:24],
              duplicate_sites=duplicate,unaligned=sum((addr-first)%8!=0 for addr in seen),
              expected=190,pure_virtual=sum(n=='___cxa_pure_virtual' for n in slots.values()))
    if diag is not None:
        diag.write_text(json.dumps(info))
        print('ABI layout:',json.dumps(info),flush=True)
    need(raw_end==end,'ambiguous symbol boundary')
    need(span==190 and (end-first)%8==0,'slot span: '+str(span))
    need(not missing and not duplicate and not info['unaligned'],'incomplete relocation map')
    return [slots[first+8*i] for i in range(span)]
def main(tree,src,out):
    need(platform.system()=='Darwin','macOS build required')
    need(run('git','-C',src,'rev-parse','HEAD')=='e45fbe30a7879e0b16e26dddb78538f1b00e0bff','storage pin')
    need(not run('git','-C',src,'status','--porcelain'),'dirty storage source')
    need(run('git','-C',tree/'.cache/xnu-work','rev-parse','HEAD')=='c54f35ca767986246321eb901baf8f5ff7923f6a','XNU pin')
    need(sha(src/'IOBlockStorageDevice.h')==order['header_hash'],'header mismatch')
    [f]=list((tree/'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/iokit').rglob('IOPlatformExpert.cpo.json'))
    record=json.loads(f.read_text().strip().rstrip(','))
    out.mkdir(exist_ok=False);inc=out/'include/IOKit/storage';inc.mkdir(parents=True)
    for h in src.glob('*.h'):shutil.copyfile(h,inc/h.name)
    sdk=Path(run('xcrun','--sdk','macosx','--show-sdk-path'))
    shutil.copyfile(sdk/'usr/include/TargetConditionals.h',out/'include/TargetConditionals.h')
    shutil.copyfile(f,out/f.name)
    cmd=command(record,src,out,tree)
    (out/'command.json').write_text(json.dumps(cmd))
    need(Path(cmd[0]).name in ('clang','clang++','clang-17','clang-18','clang-19','clang-20','clang-21','clang-22'),'compiler')
    need(len([a for a in cmd if a.endswith('IOBlockStorageDevice.cpp')])==1,'source substitution')
    subprocess.run(cmd,check=True,cwd=record['directory'])
    obj=out/'ref.o';methods=parse(obj.read_bytes(),out/'layout.json');compare(methods)
    sizes={}
    for cls,expected in [('IOService',136),('IOBlockStorageDevice',144)]:
        dwarf=run('xcrun','dwarfdump','--name='+cls,'--show-children',obj)
        values={int(v,16) for v in re.findall(r'DW_AT_name\s+\("'+cls+r'"\)[\s\S]{0,200}?DW_AT_byte_size\s+\((0x[0-9a-fA-F]+)\)',dwarf)}
        need(values=={expected},cls+' size not confirmed '+str(values));sizes[cls]=expected
    (out/'result.json').write_text(json.dumps(dict(sizes=sizes,methods=methods,object_sha256=sha(obj),record_sha256=sha(f),baseline=layout['kernel'],hardware_verified=False,pure_signatures_verified=False),indent=2))
if __name__=='__main__':main(*(Path(p).resolve() for p in sys.argv[1:]))
