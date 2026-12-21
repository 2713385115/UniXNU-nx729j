"""Host-only adaptive generator for 8796. No edits to the XNU RPC boundary."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
SOURCE = 'https://raw.githubusercontent.com/Nyktis/iig-port/ea6d147d668ca15d490da638012243fcd705f30d/iig.cpp'
ADAPT = ('https://raw.githubusercontent.com/shenli99/UniXNU-mh2lm/'
         'bd3ee7e04512827ff7da3980a5f0923db47832f4/patches/toolchain/0001-iig-port-auto-iorpc.patch')
HEADERS = 'https://raw.githubusercontent.com/llvm/llvm-project/llvmorg-18.1.8/clang/include/clang-c/'
PINS = json.loads((HERE/'iig-pins.json').read_bytes())


def need(ok, message):
    if not ok:
        raise ValueError(message)


def verify(name, data):
    need(hashlib.sha256(data).hexdigest()==PINS[name], 'input digest: '+name)
    return data


def fetch(name, url):
    try:
        with urlopen(url, timeout=45) as response:
            return verify(name, response.read(2_000_000))
    except OSError as exc:
        raise ValueError(f"download {name}: {getattr(exc, 'code', type(exc).__name__)}") from exc


def prepare(u, dest, get=fetch):
    dest.mkdir(parents=True, exist_ok=False)
    src = dest/'iig.cpp'
    src.write_bytes(get(src.name, SOURCE))
    darwin = u/'scripts/linux/iig-port-darwin-target.patch'
    for patch in (verify(darwin.name, darwin.read_bytes().replace(b'\r\n', b'\n')),
                  get('auto-iorpc.patch', ADAPT)):
        subprocess.run(['git','-c','core.autocrlf=false','apply','--no-index','--whitespace=nowarn','-'],
                       cwd=dest, input=patch, check=True)
    verify('patched.cpp', src.read_bytes())
    inc = dest/'clang-c'
    inc.mkdir()
    for name in PINS:
        if name.endswith('.h'):
            (inc/name).write_bytes(get(name, HEADERS+name))
    return src


def build(u, dest):
    src = prepare(u, dest)
    cc = Path(subprocess.check_output(['xcrun','--sdk','macosx','--find','clang++'],text=True).strip())
    lib = cc.parent.parent/'lib/libclang.dylib'
    need(lib.is_file(), 'Xcode libclang unavailable')
    binary = dest/'iig-8796'
    subprocess.run(['xcrun','--sdk','macosx','clang++','-std=c++17','-I',dest,src,lib,
                    '-Wl,-rpath,'+str(lib.parent),'-o',binary],check=True)
    need(subprocess.check_output([binary,'--version'],text=True).strip()=='DriverKit-440','IIG version')
    launcher = dest/'iig'
    launcher.write_text('#!/bin/sh\nexec python3 "$NX729J_IIG_SCRIPT" generate "$@"\n')
    launcher.chmod(0o755)
    print('Pinned adaptive iig-port built for XNU 8796')


def check_generated(text):
    need('kernelContent' not in text,'unexpected five-field IORPC generator output')


def generate(args):
    # IIG is selected by the XNU MakeInc.cmd environment, only for this build.
    root = Path(os.environ['IIG']).parent
    extra = []
    if '--' in args:
        extra = ['--target=arm64-apple-ios16.5','-resource-dir='+os.environ['NX729J_IIG_RESOURCE']]
    result = subprocess.run([root/'iig-8796',*args,*extra],
                            env=dict(os.environ,UNIXNU_IIG_KERNEL_CONTENT='0'))
    if result.returncode:
        raise SystemExit(result.returncode)
    if '--impl' in args:
        impl = Path(args[args.index('--impl')+1])
        data = impl.read_text()
        check_generated(data)
        if impl.name=='OSObject.iig.cpp':
            need('IORPCMessageFromMach(' in data,'missing OSObject legacy dispatch')
            (root/'osobject.checked').write_text(hashlib.sha256(impl.read_bytes()).hexdigest())


def check(u):
    src = u/'out/nx729j/ios-16.5-20F66/nx729j/tree/.cache/xnu-work'
    proof = Path(os.environ['IIG']).parent/'osobject.checked'
    need(proof.is_file(),'missing OSObject IIG proof')
    digest = proof.read_text()
    need(len(digest)==64 and all(c in '0123456789abcdef' for c in digest),'invalid OSObject proof')
    print('::notice::OSObject legacy IIG output SHA-256: '+digest)
    for name in ('iokit/IOKit/IORPC.h','iokit/DriverKit/IORPC.h','iokit/Kernel/IOUserServer.cpp'):
        raw = (src/name).read_bytes()
        need(raw==subprocess.check_output(['git','-C',src,'show','HEAD:'+name]),'modified RPC source')
    header = (src/'iokit/IOKit/IORPC.h').read_text()
    layout = header.split('struct IORPC {',1)[1].split('};',1)[0]
    probe = ('struct IORPCMessageMach; typedef __UINT32_TYPE__ uint32_t;\nstruct IORPC {'+layout+'};\n'
             'static_assert(sizeof(IORPC)==24 && alignof(IORPC)==8);\n')
    for field, offset in [('message',0),('reply',8),('sendSize',16),('replySize',20)]:
        probe += f'static_assert(__builtin_offsetof(IORPC,{field})=={offset});\n'
    for mode in ('-DKERNEL=1','-UKERNEL'):
        subprocess.run(['xcrun','--sdk','iphoneos','clang++','-target','arm64-apple-ios16.5',
                        '-std=c++17','-nostdinc',mode,'-x','c++','-fsyntax-only','-'],
                       input=probe,text=True,check=True)
    print('::notice::IORPC 8796: pristine headers and dispatch; 24 bytes, alignment 8, offsets 0/8/16/20')


def main():
    action = sys.argv[1]
    if action=='build':
        build(Path(sys.argv[2]).resolve(),Path(sys.argv[3]).resolve())
    elif action=='generate':
        generate(sys.argv[2:])
    elif action=='check':
        check(Path(sys.argv[2]).resolve())
    else:
        raise SystemExit('expected build, generate or check')


if __name__=='__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        detail = type(exc).__name__
        if type(exc) is ValueError:
            detail = str(exc)
        elif isinstance(exc, subprocess.CalledProcessError):
            detail = f'{Path(exc.cmd[0]).name} exited {exc.returncode}'
        print('::error::IIG 8796: '+detail, file=sys.stderr)
        raise SystemExit(1) from exc
