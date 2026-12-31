"""Static check of same-run NX729J boot inputs. Optional verified FAT and sealed stage 3 transport."""
import ctypes as ct
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace

import check_fv
from cloud import OS, check_prelink
from verify import CONFIG, HERE, Q, git, need, read_apple, volume_manifest, check_panic_adt, check_generated, require_session, begin_session

CACHES = ('StaticTrustCache', 'Cryptex1,SystemTrustCache')


def verified_modules(source, manifest):
    from unixnu.ipsw import im4p_payload
    need(hashlib.sha256(manifest).hexdigest() == Q['build_manifest_sha256'], 'manifest digest')
    entries = source.identity['Manifest']
    volume_manifest(entries)
    for name in CACHES:
        raw = source.read(name)
        need(hashlib.sha384(raw).digest() == entries[name]['Digest'], 'trust cache digest')
        yield raw, im4p_payload(raw)


def bundle(u, tmp, modules):
    paths, bodies = [], []
    for i, (raw, body) in enumerate(modules):
        path = tmp/f'trust{i}.im4p'
        path.write_bytes(raw)
        paths.append(path)
        bodies.append(body)
    need(len(bodies) == 2, 'trust module count')
    out = tmp/'original.trustcache'
    subprocess.run([sys.executable, u/'scripts/bundle-ipsw-trust.py', out, *paths],
                   check=True, stdout=subprocess.DEVNULL)
    data = out.read_bytes()
    need(data == struct.pack('<III', 2, 12, 12+len(bodies[0])) + b''.join(bodies),
         'original trust cache changed')
    from fat_probe import check_trust_bundle
    check_trust_bundle(data)
    return data


def fetch(u, tmp):
    from unixnu import ipsw
    ctx = SimpleNamespace(board=CONFIG, out_root=u/'out')
    source = ipsw.Ipsw(ctx, spec=CONFIG['ipsw']['url'])
    try:
        return bundle(u, tmp, verified_modules(source, source.zip.read('BuildManifest.plist')))
    finally:
        source.zip.close()
        source.stream.close()


def tree_input(ctx, *, identity='1'):
    from unixnu import devicetree
    dtb = devicetree.compile_hardware(ctx)
    expected = json.loads((HERE.parents[1]/'docs/host.json').read_bytes())['dtb_sha256']
    need(hashlib.sha256(dtb.read_bytes()).hexdigest() == expected, 'hardware DTB digest')
    # Synthetic seed, no mount target, no Data ramdisk.
    policies = bool(ctx.board.get('payload', {}).get('root_policies'))
    plain = devicetree.generate(dtb, ctx.board, unique_chip_id=identity, root_policies=policies)
    adt = devicetree.generate(dtb, ctx.board, unique_chip_id=identity, trust=True, root_policies=policies)
    tree = read_apple(adt)
    root = '/device-tree'
    need(tree[root]['model'] == b'iPhone10,6\0' and
         tree[root]['compatible'].split(b'\0')[:3] == [b'D221AP', b'nubia,nx729j', b'qcom,sm8550'],
         'ADT identity')
    need('root-matching' not in tree[root+'/chosen'], 'stale root volume')
    mm = tree[root+'/chosen/memory-map']
    baseline = read_apple(plain)
    # Ignore only fresh entropy in decoded comparison copies; do not change either ADT.
    for decoded in (tree, baseline):
        check_panic_adt(decoded)
        check_generated(decoded)
        need(len(decoded[root+'/chosen'].pop('random-seed')) == 256, 'ADT seed length')
    need(mm.pop('TrustCache') == bytes(16) and tree == baseline, 'unexpected ADT delta')
    return adt, plain


def parser_source(driver):
    # Follow the host shims in DarwinBoot/Test/test-{kernel-parser,adt-window}.py.
    src = (driver/'DarwinBoot.c').read_text()
    def section(first, after):
        start = src.index(first)
        return src[start:src.index(after, start)]
    header = """
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "WindowSize.h"
typedef uint8_t UINT8; typedef uint32_t UINT32; typedef uint64_t UINT64;
typedef size_t UINTN; typedef int BOOLEAN; typedef char CHAR8; typedef int EFI_STATUS;
#define STATIC static
#define CONST const
#define VOID void
#define TRUE 1
#define FALSE 0
#define EFI_SUCCESS 0
#define EFI_LOAD_ERROR 1
#define EFI_UNSUPPORTED 3
#define EFI_ERROR(s) ((s) != EFI_SUCCESS)
#define MAX_UINTN SIZE_MAX
#define MAX_UINT64 UINT64_MAX
#define SIZE_256MB 0x10000000ULL
#define SIZE_32MB 0x2000000ULL
#define SIZE_2MB 0x200000ULL
#define SIZE_16KB 0x4000ULL
#define EFI_PAGE_MASK 4095
#define EFI_PAGE_SIZE 4096
#define DARWIN_INPUT_COUNT 2
#define DARWIN_INPUT_RECORD_SIZE 32
#define MIN(a,b) ((a)<(b)?(a):(b))
#define MAX(a,b) ((a)>(b)?(a):(b))
#define ALIGN_VALUE(a,b) (((a)+(b)-1)&~((b)-1))
#define AsciiStrCmp strcmp
#define CompareMem memcmp
#define ZeroMem(p,n) memset(p,0,n)
static const void *ScanMem8(const void *p,size_t n,int v){return memchr(p,v,n);}
static BOOLEAN IsZeroBuffer(const void *p,size_t n){
  const UINT8 *b=p; while(n--){if(*b++)return FALSE;} return TRUE;
}
static UINT32 U32(const void *p){UINT32 v;memcpy(&v,p,4);return v;}
static UINT64 U64(const void *p){UINT64 v;memcpy(&v,p,8);return v;}
"""
    code = section('#define WINDOW_SIZE', 'STATIC EFI_HANDLE')
    code += section('STATIC\nEFI_STATUS\nParseKernelHeader', 'STATIC\nEFI_STATUS\nGetMap')
    code += section('STATIC\nVOID\nPlaceImage (', '// The table for free memory outside the window')
    # IORT is invoked by the firmware handoff, not by this host parser.
    # Strip only its standalone include; an actual new call must fail compilation.
    code = ''.join(line for line in code.splitlines(keepends=True)
                   if line.rstrip('\r\n') != '#include "nx-iort-probe.h"')
    return header + code + """
int probe(const UINT8 *image, UINTN n, const UINT8 *tree, UINTN size,
          const UINT8 *cache, UINTN bytes, UINT64 *out) {
  KERNEL k;
  LAYOUT l;
  UINTN at=0, r=MAX_UINTN, t=MAX_UINTN, a=MAX_UINTN, p=MAX_UINTN;
  UINTN x=MAX_UINTN, cap=0, in=MAX_UINTN;
  UINT64 window=0, floor=0;
  BOOLEAN packed=FALSE;
  if(n>KERNEL_LIMIT || ParseKernel(image,n,&k)!=EFI_SUCCESS) return 1;
  if(!AdtNode(tree,size,&at,0,3,&r,&t,&a,&p,&window,&floor,&packed,&x,&cap,&in)
     || at!=size || !AdtWindowConsistent(floor,x)) return 2;
  if(packed || r!=MAX_UINTN || a!=MAX_UINTN || p==MAX_UINTN || x!=MAX_UINTN ||
     t==MAX_UINTN || !IsZeroBuffer(tree+t,16) || !IsZeroBuffer(tree+p,16)) return 3;
  if(!ValidTrustCaches(cache,bytes)) return 4;
  if(!window) window=WINDOW_SIZE;
  if(k.Base>MAX_UINT64-window) return 5;
  // A relative layout only: there is no EFI allocation on the host.
  PlaceImage(0,&k,size,0,bytes,0,0,&l);
  if(l.Used>window-BLOCK_SIZE || l.Args<k.End-k.Base || l.Tree<l.Args+SIZE_16KB ||
     l.TrustCache<l.Tree+size || l.Used<l.TrustCache+bytes) return 6;
  out[0]=k.Count; out[1]=k.End-k.Base; out[2]=l.Used; out[3]=window;
  return 0;
}
"""


def probe(driver, tmp, image, tree, plain, cache):
    c, lib = tmp/'probe.c', tmp/'probe.dylib'
    c.write_text(parser_source(driver))
    subprocess.run(['clang','-std=c11','-Wall','-Wextra','-Werror','-shared','-fPIC',
                    '-I',driver,c,'-o',lib], check=True)
    fn = ct.CDLL(str(lib)).probe
    fn.argtypes = [ct.c_char_p, ct.c_size_t]*3 + [ct.POINTER(ct.c_uint64)]
    def run(k, t, b):
        result = (ct.c_uint64*4)()
        status = fn(k,len(k),t,len(t),b,len(b),result)
        return status, list(result)
    status, layout = run(image, tree, cache)
    need(status == 0, 'driver parser stage '+str(status))
    for k,t,b,expected in [(image[:31],tree,cache,1), (image,tree[:-1],cache,2),
                           (image,plain,cache,3), (image,tree,cache[:-1],4)]:
        need(run(k,t,b)[0] == expected, 'negative control '+str(expected))
    print('::notice::DarwinBoot static: segments=%d span=%d used=%d window=%d; four controls passed' % tuple(layout))


def check_package(work):
    out = work/'package/Build/Out/AARCH64-DEBUG'
    for name, subsystem in [('UniXNU',10), ('UniXNUDxe',11), ('UniXNURamDiskDxe',11)]:
        b = (out/(name+'.efi')).read_bytes()
        off = struct.unpack_from('<I',b,60)[0]
        need(b[:2]==b'MZ' and b[off:off+6]==b'PE\0\0\x64\xaa' and
             struct.unpack_from('<H',b,off+24)[0]==0x20b and
             struct.unpack_from('<H',b,off+24+68)[0]==subsystem, 'package PE: '+name)


def main(u, board, fw, *, fat=False, stage3=False, entry=False, mmu6=False, vm9=False, pe12=False, serial9=False, console9=False):
    need(not console9 or (entry and not any((mmu6, vm9, pe12, serial9))), 'console9 requires a single entry probe')
    need(not serial9 or (entry and not any((mmu6, vm9, pe12))), 'serial9 requires a single entry probe')
    need(not pe12 or (entry and not mmu6 and not vm9), 'pe12 requires a single entry probe')
    need(not vm9 or (entry and not mmu6), 'vm9 requires entry without mmu6')
    need(not mmu6 or entry, 'mmu6 requires --entry')
    need(not entry or (stage3 and fat), 'entry requires sealed FAT transport')
    sys.path.insert(0,str(u/'scripts'))
    from unixnu import cli
    ctx = cli.Context(cli.parser().parse_args(['build','kernel','-D',str(board),'--os',OS]))
    need(ctx.board['ipsw']==CONFIG['ipsw'] and ctx.name=='nx729j','board')
    pins = json.loads((HERE.parents[1]/'docs/pins.json').read_bytes())
    db = u/'drivers/DarwinBoot'
    need(git(u,'rev-parse','HEAD').decode().strip()==Q['unixnu_revision'] and
         git(db,'rev-parse','HEAD').decode().strip()==pins['modules']['DarwinBoot'] and
         not git(db,'diff','HEAD','--','DarwinBootPkg'), 'DarwinBoot source drift')
    check_prelink(u)
    check_package(ctx.work)
    fv = fw/'Build/nx729jPkg/DEBUG_CLANGPDB/FV'
    check_fv.check((fv/'SILICIUM_UEFI.fd').read_bytes(), (fv/'FVMAIN.Fv').read_bytes())
    image = (ctx.work/'kernel/kernel.macho').read_bytes()
    source_image = image
    identity = '1'
    session = None
    if stage3:
        need(fat,'stage3 requires prior FAT verification')
        ctx.board,session = begin_session(ctx.board,image)
        identity = session.unique_chip_id_hex
        need(isinstance(identity,str) and 1<=len(identity)<=16 and
             all(c in '0123456789abcdefABCDEF' for c in identity) and int(identity,16)>0,
             'invalid static development identity')
    tree, plain = tree_input(ctx,identity=identity)
    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp)
        cache = fetch(u,tmp)
        need(0 < len(cache) <= 16<<20 and 0 < len(tree) <= 16<<20, 'loader input size')
        print(f'::notice::NX729J 20F66: ADT={len(tree)} original trust bundle={len(cache)}; no ramdisk or device')
        if fat:
            import fat_probe
            tree = fat_probe.build(ctx,tmp,image,tree,cache,identity=identity)
        diagnostic = None
        if entry:
            from entry_probe import instrument
            image, diagnostic = instrument(u,tmp,image,mmu6=mmu6,vm9=vm9,pe12=pe12,serial9=serial9,console9=console9)
        if stage3:
            need(image == source_image, 'instrumentation changed authenticated Mach-O; prepare final kernel before session')
        import r4_driver
        staged = u.parent/'R4DarwinBoot'
        need((ctx.tree/'drivers/DarwinBoot').resolve(strict=True) == staged.resolve(strict=True), 'R4 build link')
        driver = r4_driver.compare_module(u,fw,HERE,staged)
        r4_driver.verify_fv((fv/'FVMAIN.Fv').read_bytes())
        probe(driver,tmp,image,tree,plain,cache)
        if stage3:
            require_session(read_apple(tree),session=session,adt=tree,kernel=image,cache=cache)
            need(fat, 'stage3 requires prior FAT verification')
            from stage3 import export
            export(ctx,fw,tmp,image,tree,cache,diagnostic=diagnostic)


if __name__ == '__main__':
    try:
        import argparse
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument('paths', nargs=3, type=Path, metavar='PATH')
        parser.add_argument('--fat', action='store_true')
        parser.add_argument('--stage3',action='store_true')
        parser.add_argument('--entry',action='store_true')
        parser.add_argument('--mmu6',action='store_true')
        parser.add_argument('--vm9',action='store_true')
        parser.add_argument('--pe12',action='store_true')
        parser.add_argument('--serial9',action='store_true')
        parser.add_argument('--console9',action='store_true')
        options = parser.parse_args()
        main(*(s.resolve() for s in options.paths), fat=options.fat, stage3=options.stage3, entry=options.entry, mmu6=options.mmu6, vm9=options.vm9, pe12=options.pe12, serial9=options.serial9, console9=options.console9)
    except Exception as exc:
        label = type(exc).__name__
        if type(exc) is ValueError and str(exc).isascii() and len(str(exc)) <= 70:
            label += ': '+str(exc).replace('\n',' ').replace('\r',' ')
        print('::error::Static handoff: '+label)
        raise
