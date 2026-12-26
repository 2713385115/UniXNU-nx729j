"""Collect only unbound driver evidence on GitHub-hosted macOS."""
from pathlib import Path
import hashlib,json,os,re,subprocess as sp
def sha(b):return hashlib.sha256(b).hexdigest()
def need(ok,msg):
 if not ok:raise ValueError(msg)
def main():
 t=Path(os.environ['RUNNER_TEMP'])
 paths={k:Path('build/software-aes')/k for k in ('NativeAES.o','libSoftwareAES.a','compile-command.json')}
 paths.update({'slots.json':t/'r6u-slots.json','IOPlatformExpert.cpo.json':Path('build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/iokit/DEVELOPMENT/IOPlatformExpert.cpo.json')})
 files={}
 for k,p in paths.items():
  need(p.is_file() and not p.is_symlink() and 0<p.stat().st_size<16*1024**2,k)
  files[k]=p.read_bytes()
 d=json.loads(files['slots.json'])
 need(d['object_sha256']==sha(files['NativeAES.o']) and len(d['slot_hashes'])==181,'slot report')
 files['compiler.txt']=b'\n'.join(sp.check_output(cmd) for cmd in (['xcrun','clang','--version'],['xcodebuild','-version'],['xcrun','--sdk','iphoneos','--show-sdk-version']))
 sources=['scripts/build-arm-driver.py','drivers/SoftwareAES/NativeAES.cpp','drivers/SoftwareAES/OriginalAESABI.h','scripts/kernel_target.py','kits/XnuPrelink/native_prelink.py','components.toml']
 inputs={k:sha(Path(k).read_bytes()) for k in sources}
 inputs['compile_only.py']=sha(Path(__file__).with_name('compile_only.py').read_bytes())
 meta=dict(target='NX729J/20F66',run=os.environ['GITHUB_RUN_ID'],commit=os.environ['GITHUB_SHA'],
           env={k:os.environ[k] for k in ('UNIXNU_XNU_ARCH','UNIXNU_XNU_COMMIT','UNIXNU_IOS_VERSION')},
           unixnu='733ec93c4b6e41e9b08eef71c7062a9f4758418f',driver='f0a748968973a1eb865d431e358cf1be902dbb11',
           inputs=inputs,files={k:sha(b) for k,b in files.items()},linked=False,authenticated=False)
 files['manifest.json']=json.dumps(meta,sort_keys=True,indent=2).encode()
 dest=t/'r7h-only';dest.mkdir(mode=0o700)
 for name,b in files.items():
  need(not re.search(rb'github_pat_|gh[pousr]_[A-Za-z0-9]{30}|-----BEGIN [A-Z ]*PRIVATE KEY|Authorization: Bearer|/Users/(?!runner/|Shared/)[^/\s]+/|[a-zA-Z0-9._+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}',b),'review required: '+name)
  with (dest/name).open('xb') as f:f.write(b)
 print('::notice::R7H manifest sha256='+sha(files['manifest.json']))
if __name__=='__main__':main()
