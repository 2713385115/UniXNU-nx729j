"""Run inside the prepared 8796 UniXNU build tree. Compile only; no binding or image."""
import sys,os,json,subprocess as sp,hashlib,struct
from pathlib import Path
root=Path.cwd()
recipe=root/'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/iokit/DEVELOPMENT/IOPlatformExpert.cpo.json'
def need(ok,msg):
 if not ok:raise SystemExit(msg)
def main():
 need(recipe.is_file(),'STOP: missing XNU 8796 IOPlatformExpert.cpo.json')
 record=json.loads(recipe.read_text().strip().rstrip(','))
 need(Path(record['directory']).is_dir() and record['file'].endswith('IOPlatformExpert.cpp'),'wrong compile record')
 need(os.getenv('UNIXNU_XNU_COMMIT')=='c54f35ca767986246321eb901baf8f5ff7923f6a','wrong XNU revision')
 need(os.getenv('UNIXNU_XNU_ARCH')=='arm64' and os.getenv('UNIXNU_IOS_VERSION')=='16.5','wrong deployment')
 sys.path[:0]=[str(root/'scripts'),str(root/'kits/XnuPrelink')]
 from kernel_target import check_object
 from native_prelink import macho
 sp.run([sys.executable,'scripts/build-arm-driver.py','SoftwareAES'],check=True)
 data=(root/'build/software-aes/NativeAES.o').read_bytes()
 check_object(data,'SoftwareAES')
 h=macho(data)
 pos,=[p for cmd,p,n in h['commands'] if cmd==2]
 off,count,st,sz=struct.unpack_from('<4I',data,pos+8)
 syms=[]
 for i in range(count):
  n,k,j,_,va=struct.unpack_from('<IBBHQ',data,off+16*i)
  syms.append((data[st+n:data.index(b'\0',st+n,st+sz)].decode(),va,j))
 _,vt,sec=next(s for s in syms if s[0]=='__ZTV9NativeAES')
 need(sec>0,'undefined vtable')
 section=[s for g in h['segments'] for s in g['sections']][sec-1]
 at,num=struct.unpack_from('<II',data,section['command_offset']+56)
 rel={}
 for i in range(num):
  addr,f=struct.unpack_from('<II',data,at+i*8)
  if f>>27&1 and f>>28==0 and f>>25&3==3:
   need(section['va']+addr not in rel,'duplicate relocation')
   rel[section['va']+addr]=syms[f&0xffffff][0]
 start=vt+16
 slots=[rel.get(start+8*i) for i in range(181)]
 need(all(slots) and start+181*8 not in rel,'unconfirmed 181-slot layout')
 need(sum('9NativeAES10performAES' in s for s in slots)==2,'performAES overloads')
 hashes=[hashlib.sha256(s.encode('ascii')).hexdigest() for s in slots]
 result=dict(schema=1,object_sha256=hashlib.sha256(data).hexdigest(),slot_hashes=hashes)
 dest=Path(os.environ['RUNNER_TEMP'])/'r6u-slots.json'
 with dest.open('x',encoding='ascii') as f:json.dump(result,f)
 print(json.dumps(dict(object_sha256=hashlib.sha256(data).hexdigest(),slots=len(slots),bound=False,abi_fully_verified=False)))
if __name__=='__main__':main()
