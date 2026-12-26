"""Read a fresh XNU compile record and test only isolated registry objects."""
from pathlib import Path
import sys,re,os,hashlib,struct,tempfile,json,subprocess as sp
def need(ok,msg):
 if not ok:raise ValueError(msg)
def adapt(s,patch):
 lines=patch.split('@@\n',1)[1].splitlines(True)
 old=''.join(l[1:] for l in lines if l.startswith((' ','-')))
 new=''.join(l[1:] for l in lines if l.startswith((' ','+')))
 need(old and s.count(old)==1 and 'NativeAES;' not in s,'registry anchor')
 return s.replace(old,new)
def macro(args):
 flags=[]
 for i,x in enumerate(args):
  need(not x.startswith(('@','-Wp,','-Xpreprocessor')),'indirect arguments')
  if x in ('-D','-U'):x+=args[i+1]
  if re.match(r'^-[DU]XNU_NATIVE_AES(?:=|$)',x):flags.append(x)
 need(len(flags)<=1,'ambiguous macro')
 state={'-DXNU_NATIVE_AES=1':'on','-DXNU_NATIVE_AES':'on','-DXNU_NATIVE_AES=0':'off','-UXNU_NATIVE_AES':'off','':'absent'}
 need(not flags or flags[0] in state,'unknown macro')
 return state[flags[0] if flags else '']
def registry(data):
 from kernel_target import check_object
 check_object(data,'KernelConfigTables')
 from native_prelink import macho
 options=[]
 for g in macho(data)['segments']:
  for sec in g['sections']:
   if sec['name']!='__cstring':continue
   off=sec['fileoff']
   options.extend(x for x in data[off:off+sec['size']].split(bytes(1)) if b'IOPanicPlatform;' in x)
 need(len(options)==1,'ambiguous registry')
 return options[0]
def verify(ref,on):
 need(ref.endswith(b')') and b'NativeAES;' not in ref and b'ArmDTPlatform;' in ref,'baseline')
 need(on.startswith(ref[:-1]) and on.endswith(b'})') and on.count(b'NativeAES;')==1,'unexpected registry delta')
 tail=on[len(ref)-1:]
 fields=re.findall(rb"'(\w+)'\s*=\s*([^;]+);",tail)
 need(len(fields)==4 and dict(fields)=={b'IOClass':b'NativeAES',b'IOProviderClass':b'IOResources',b'IOResourceMatch':b'IOBSD',b'IOProbeScore':b'1000:32'},'bad match')
def test(rec,patch):
 args=rec['arguments'];source=rec['file'];cwd=Path(rec['directory'])
 need(Path(source).name=='KernelConfigTables.cpp' and args.count(source)==args.count('-o')==1,'record')
 state=macro(args)
 s=(cwd/source).read_text();candidate=adapt(s,patch)
 with tempfile.TemporaryDirectory() as td:
  d=Path(td)
  def run(text,flag):
   src=d/'KernelConfigTables.cpp';src.write_text(text)
   dest=d/(str(flag)+'.o')
   cmd=args.copy();cmd[cmd.index(source)]=str(src);cmd[cmd.index('-o')+1]=str(dest)
   for opt in ('-MF','-MJ','-serialize-diagnostics','--serialize-diagnostics'):
    if opt in cmd:cmd[cmd.index(opt)+1]=str(d/opt.strip('-'))
   need(not any(x.startswith(('-MF','-MJ')) and len(x)>3 for x in cmd),'unexpected output path')
   if flag is not None:cmd.extend(['-UXNU_NATIVE_AES','-DXNU_NATIVE_AES='+str(flag)])
   sp.run(cmd,cwd=cwd,check=True)
   return registry(dest.read_bytes())
  ref=run(s,None)
  actual=run(candidate,None)
  off=run(candidate,0);on=run(candidate,1)
  need(off==ref,'disabled registry drift')
  verify(ref,on)
  need(actual==(on if state=='on' else off),'macro propagation inconsistent')
  return dict(record_macro=state,unforced_entry=actual==on,control_off=True,control_on=True,linked=False)
if __name__=='__main__':
 sys.path[:0]=[str(Path.cwd()/p) for p in ('scripts','kits/XnuPrelink')]
 record=Path('build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/iokit/DEVELOPMENT/KernelConfigTables.cpo.json')
 result=test(json.loads(record.read_text().strip().rstrip(',')),Path(__file__).with_name('native-aes-8796.review.patch').read_text())
 print(json.dumps(result))
 need(result['record_macro']=='on' and result['unforced_entry'],'AES macro not propagated')
