"""Read-only OS source qualification. No provisioning or board changes."""
import argparse, hashlib, json, plistlib, re, struct, subprocess, sys, tempfile, tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = tomllib.loads((HERE/'profile.toml.in').read_text(encoding='utf-8'))
Q = CONFIG['qualification']
SAMPLE = ['apple-only-cpu-tunables', 'architectural-timer-entry', 'armvirt-platform-personality', 'cxx-flag-dependencies', 'external-archive-dependencies', 'kernel-sdk-root', 'local-availability', 'native-4k-bootstrap-capacity', 'native-dt-panic-region', 'non-apple-cache-monitor', 'non-apple-iommu-bootstrap', 'non-apple-pmap-field', 'source-corecrypto14-bootstrap', 'source-machine-layer', 'source-pthread-bootstrap']
CLANG_PATCH = HERE/'xcode26-auto-init-8796.patch'
UIO_PATCH = HERE/'xcode26-uio-stackbuf-8796.patch'
RPC_HEADERS = ('iokit/DriverKit/IORPC.h','iokit/IOKit/IORPC.h')
RPC_SERVER = 'iokit/Kernel/IOUserServer.cpp'
KPC_PATCH = HERE/'kperf-without-kpc-8796.patch'
RECORD_PATCH = HERE/'compile-records-8796.patch'
JIT_PATCH = HERE/'pthread-jit-entitled-callback-8796.patch'
JIT_HEADER = 'bsd/sys/pthread_shims.h'
JIT_SOURCE = 'bsd/pthread/pthread_shims.c'
FLAGS_PATCH = HERE/'cflags-extra-8796.patch'
USB_PATCH = HERE/'nx729j-8796.121.2-usblog.patch'
ORDER_PATCH = HERE/'nx729j-45h-order.patch'
REG_PATCH = HERE/'nx729j-45i-reg-status.patch'
LIFETIME_PATCH = HERE/'nx729j-45j-reg-lifetime.patch'
SCREEN_PATCH = HERE/'nx729j-45k-screen.patch'
ADT_OBSERVER = HERE/'nx729j-45o-adt-observe.patch'
CHOSEN538 = HERE/'nx729j-538-chosen.patch'
INSET_PATCH = HERE/'nx729j-45p-console-inset.patch'
SNAPSHOT_PATCH = HERE/'nx729j-45r-platform-snapshot.patch'
UFS_PERSONALITY_PATCH = HERE/'native-ufs-personality-8796.patch'
SOURCE_STORAGE_RUNTIME_PATCH = HERE/'native-source-storage-runtime-8796.patch'
LOCAL_PATCHES = (CLANG_PATCH,UIO_PATCH,KPC_PATCH,RECORD_PATCH,JIT_PATCH,FLAGS_PATCH,USB_PATCH,UFS_PERSONALITY_PATCH,SOURCE_STORAGE_RUNTIME_PATCH)
SPARSE = 'xnu-10063.141.1-sparse-index.patch'
RECORD_RULE = 'makedefs/MakeInc.rule'
KPC_FILES = ('osfmk/kperf/kperf_kpc.h','osfmk/kperf/kperf_kpc.c','osfmk/kperf/action.c',
             'osfmk/arm64/pcb.c','osfmk/kern/sched_prim.c')
REPLACED = {"apple-only-cpu-tunables", "external-archive-dependencies", "source-machine-layer"}


def need(ok, message):
    if not ok:
        raise ValueError(message)


def git(repo, *args):
    return subprocess.check_output(['git','-C',str(repo),*args])


def stage_probe(root,probe):
    """Stage a static prelink trial only in a fresh, disposable checkout."""
    import shutil
    device=HERE.parents[1]
    name=CONFIG['os']['name']
    need(name=='ios-16.5-20F66','unexpected OS')
    target=root/'profiles/os'/name
    need(not target.exists() and not probe.exists(), 'use fresh staging directories')
    target.joinpath('configs').mkdir(parents=True)
    shutil.copyfile(HERE/'profile.toml.in',target/'profile.toml')
    shutil.copyfile(HERE/'ios.config',target/'configs/ios.config')
    patchdir=target/'patches/xnu'
    patchdir.mkdir(parents=True)
    shutil.copyfile(HERE/'series',patchdir/'series')
    need(hashlib.sha256(CHOSEN538.read_bytes().replace(b'\r\n',b'\n')).hexdigest() == '8706c7db4290d4f859661d3d7a6879d25d7ae77ccd224c8aaa0dfe49d3bb3b2b','538 stage digest')
    (root/'scripts').mkdir(exist_ok=True)
    shutil.copyfile(HERE/'build-nx-usblog.py',root/'scripts/build-nx-usblog.py')
    for patch in (*LOCAL_PATCHES, ORDER_PATCH, REG_PATCH, LIFETIME_PATCH, SCREEN_PATCH, ADT_OBSERVER, CHOSEN538, INSET_PATCH, SNAPSHOT_PATCH):
        shutil.copyfile(patch,patchdir/patch.name)
    for key in SAMPLE:
        if key in REPLACED:
            src=HERE/(key+'-8796.patch')
            shutil.copyfile(src,patchdir/src.name)
    (probe/'configs').mkdir(parents=True)
    defconfig='nx729j_defconfig'
    for folder in ('dts','package'):
        shutil.copytree(device/folder,probe/folder)
    shutil.copyfile(HERE/'prelink20.py',probe/'package/prelink20.py')
    shutil.copyfile(device/'unixnu.lock',probe/'unixnu.lock')
    for rel in ('feeds.toml','configs/'+defconfig):
        shutil.copyfile(device/rel,probe/rel)
    # Exclude legacy payload, package and root volume identifiers from the OS probe.
    text=(device/'board.toml').read_text().split('[payload]')[0]
    text=text.replace('ipados-17.7.11-21H461',name).replace('os:configs/ipados.config','os:configs/ios.config')
    text=text.replace('    "SoftwareAES",\n','')
    need('SoftwareAES' not in text,'unexpected optional kext dependency')
    text,n=re.subn(r'patch_series = \[.*?\]', 'patch_series = ["os:patches/xnu/series"]',text,flags=re.S)
    need(n==1 and '21H461' not in text,'legacy OS selection')
    chip=tomllib.loads((device/'board.toml').read_text(encoding='utf-8'))['payload']['adt']['chip_id']
    need(chip=='207','SM8550 chip ID')
    text+='\n[payload]\npmgr_symbol = ""\nroot_policies = "{tree}/build/sheng-source-storage/root-policies.bin"\n[payload.adt]\nchip_id = "'+chip+'"\n'
    (probe/'board.toml').write_text(text,encoding='utf-8')


def check_native(board,flags):
    need(flags.get('XNU_DT_PANIC_REGION') == '1', 'BCM2837 panic-log address is invalid on NX729J')
    need(flags['XNU_SOURCE_CORECRYPTO14']=='1' and flags['XNU_CRYPTO_BOOTSTRAP']=='prelinked',
         'expected prelinked provider startup')
    spec=board['kernel']['prelink']
    need(spec==CONFIG['kernel']['prelink'] and spec['slide']=='-0x1000000' and
         spec['tool']=='kits/nx729j/prelink20.py' and len(set(spec['roots']))==30,
         'incorrect static prelink selection')
    need(flags['XNU_NATIVE_AES']=='0' and flags['XNU_NATIVE_VIRTIO_BLOCK']=='0' and
         flags['XNU_NATIVE_RAM_BLOCK']=='0','original storage prelink required')
    need('SoftwareAES' not in board['components']['include'] and
         not any('aes' in x.lower() for x in board['kernel']['archives']),'unexpected AES binding')
    need('build-corecrypto-14.py' in board['kernel']['archives'],'missing source archive')


def resolve_board(u,soc):
    """Resolve the full OS name without installing a new OS in the user's checkout."""
    import shutil
    from unittest.mock import patch
    from unixnu import config, cli, kernel, feeds, patches
    device=HERE.parents[1]
    name=CONFIG['os']['name']
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        for rel in ('feeds.toml','profiles/arch/arm64/profile.toml','profiles/arch/arm64/configs/common.config'):
            (root/rel).parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(u/rel,root/rel)
        (root/'patches/xnu').mkdir(parents=True)
        for key in SAMPLE:
            if key not in REPLACED:
                src=u/'patches/xnu'/(key+'.patch')
                shutil.copyfile(src,root/'patches/xnu'/src.name)
        probe=root/'device'
        stage_probe(root,probe)
        defconfig='nx729j_defconfig'
        args=cli.parser().parse_args(['defconfig',defconfig,'-D',str(probe),'--os',name,
                                      '--local-module','soc:sm8550='+str(soc),'--out',str(root/'out')])
        with patch.object(config,'ROOT',root):
            ctx=config.Context(args)
            cli.cmd_defconfig(ctx)
            flags=kernel.xnu_env(ctx)
            env=kernel.version_env({},ctx)
            kit=feeds.Module('kit','XnuPrelink',u/'kits/XnuPrelink')
            order=[p.stem for p in patches.plan(ctx,{('kit',kit.name):kit})]
            need(order==[k+'-8796' if k in REPLACED else k for k in SAMPLE]+[p.stem for p in LOCAL_PATCHES]+[Path(SPARSE).stem,ORDER_PATCH.stem,REG_PATCH.stem,LIFETIME_PATCH.stem,SCREEN_PATCH.stem,ADT_OBSERVER.stem,CHOSEN538.stem,INSET_PATCH.stem,SNAPSHOT_PATCH.stem],'patches.plan order')
            sources,_=feeds.read_sources(ctx)
        need(ctx.board['board']['os_profile']==name and ctx.board['soc']['name']=='sm8550','profile selection')
        need(ctx.board['ipsw']['product']=='iPhone10,6' and ctx.board['ipsw']['build']=='20F66','OS identity')
        need(sources[('refer','xnu')]['commit']==CONFIG['os']['xnu_revision'],'resolved XNU feed')
        expect={'XNU_ARCH':'arm64','XNU_TARGET':'ios','IOS_VERSION':'16.5','IPSW_BUILD':'20F66',
                'XNU_COMMIT':CONFIG['os']['xnu_revision'],'XNU_DARWIN':'22.5.0',
                'DRIVERKIT_TAG':'xnu-8796.121.2','TRUSTCACHE_TAG':'xnu-8796.121.2'}
        for key,value in expect.items():
            need(env['UNIXNU_'+key]==value,'build variable '+key)
        check_native(ctx.board,flags)
        need(config.active_page_size(ctx)==4096,'page size')
        for key in ('ARMCPU','ARM_DT_PLATFORM','NATIVE_ARCH_TIMER'):
            need(flags['XNU_'+key]=='1',key)
        for key in ('NATIVE_ADRENO','NATIVE_UFS','OWNER_DATA_MOUNT'):
            need(flags['XNU_'+key]=='0',key)
        return ctx.board,dict(name=name,source_environment=expect,page_size=4096,
                              timer_hz=19200000,dt_panic_region=True,crypto_provider="prelinked",original_aes_binding=False,planned_patch_count=len(order),full_patch_series=False)


def arm64_slice(blob):
    need(len(blob) >= 8, 'Short FAT header')
    magic, count = struct.unpack_from('>II', blob)
    end = 8 + count * 20
    need(magic == 0xcafebabe and 0 < count <= 64 and end <= len(blob), 'Bad FAT table')
    ranges, selected = [], []
    for i in range(count):
        cpu, sub, offset, size, align = struct.unpack_from('>5I', blob, 8 + 20*i)
        need(end <= offset and 32 <= size <= len(blob)-offset, 'Bad FAT range')
        need(align <= 31 and offset % (1 << align) == 0, 'Bad FAT alignment')
        need(all(offset+size <= a or offset >= b for a,b in ranges), 'FAT overlap')
        ranges.append((offset,offset+size))
        if (cpu,sub) == (0x100000c,0):
            selected.append((offset,size))
    need(len(selected) == 1, 'Expected unique plain arm64 slice')
    start,size = selected[0]
    need(struct.unpack_from('<4I',blob,start) == (0xfeedfacf,0x100000c,0,2), 'Expected arm64 MH_EXECUTE')
    return blob[start:start+size]


def test_fat():
    head = struct.pack('<8I',0xfeedfacf,0x100000c,0,2,0,0,0,0)
    def fat(*entries):
        return struct.pack('>2I',0xcafebabe,len(entries))+b''.join(
            struct.pack('>5I',0x100000c,*e) for e in entries)+head*len(entries)
    good = fat((0,28,32,0))
    need(arm64_slice(good)==head, 'slice selection')
    bad = [good[:7],good[:26],good[:-1],fat((0,24,32,0)),fat((0,28,32,4)),
           fat((2,28,32,0)),fat((0,48,32,0),(0,80,32,0)),
           fat((2,48,32,0),(0,48,32,0)),good[:40]+struct.pack('<I',12)+good[44:]]
    for test in bad:
        try:
            arm64_slice(test)
        except ValueError:
            continue
        raise AssertionError('Invalid FAT accepted')
    return len(bad)


def prelink_metadata(raw):
    from native_prelink import macho, backed_offset, unserialize_xml
    segments = macho(raw)['segments']
    required = {'__PRELINK_INFO','__PRELINK_TEXT','__PLK_TEXT_EXEC','__PLK_DATA_CONST','__PRELINK_DATA'}
    need(required <= {s['name'] for s in segments if s['filesize']}, 'Missing merged segments')
    info, = [s for s in segments if s['name']=='__PRELINK_INFO']
    at = backed_offset(segments,info['va'],info['filesize'],len(raw))
    entries = unserialize_xml(raw[at:at+info['filesize']])['_PrelinkInfoDictionary']
    versions = {e['CFBundleIdentifier']:e.get('CFBundleVersion') for e in entries}
    need(len(entries)==len(versions),'Duplicate bundle')
    required = ['com.apple.filesystems.apfs','com.apple.driver.AppleARMPlatform'] + [
        'com.apple.iokit.'+k for k in ('IOHIDFamily','IOSurface','IOStorageFamily','IOGPUFamily','IOMobileGraphicsFamily')]
    from prelink20 import inventory
    inv=inventory(raw,CONFIG['kernel']['prelink']['roots'])
    need(inv['pc_relative']==235530 and len(inv['components'])==30 and len(inv['interfaces'])==7,
         'unexpected 20F66 input inventory')
    return dict(prelink_entries=len(entries),bundles={k:versions[k] for k in required},prelinked=False,
                prelink_inventory=inv)



def volume_manifest(entries):
    """Identify both volumes without fetching, mounting or qualifying their content."""
    expected = {
        'OS': Q['os_member'],
        'Cryptex1,SystemOS': '096-04666-078.dmg',
    }
    for volume, trust, root in [('OS','StaticTrustCache','SystemVolume'),
                                ('Cryptex1,SystemOS','Cryptex1,SystemTrustCache','Cryptex1,SystemVolume')]:
        expected[trust] = 'Firmware/'+expected[volume]+'.trustcache'
        expected[root] = 'Firmware/'+expected[volume]+'.root_hash'
    for name, path in expected.items():
        entry = entries.get(name, {})
        need(entry.get('Info',{}).get('Path')==path, 'unexpected volume input: '+name)
        digest = entry.get('Digest')
        need(isinstance(digest,bytes) and len(digest)==48, 'missing volume digest: '+name)
    return dict(members=expected,verified_volume_contents=False,storage_configured=False)


def verify_cache(manifest, im4p):
    import lzfse
    from unixnu.ipsw import Ipsw, im4p_payload
    need(hashlib.sha256(manifest).hexdigest() == Q['build_manifest_sha256'], 'Unexpected BuildManifest')
    source = Ipsw.__new__(Ipsw)
    source.config = CONFIG['ipsw']
    source.manifest = plistlib.loads(manifest)
    source.identity = source._identity()
    for name, field in [('KernelCache','kernel_member'), ('DeviceTree','device_tree_member'), ('OS','os_member')]:
        need(source.member(name) == Q[field], name+' identity')
    volumes = volume_manifest(source.identity['Manifest'])
    expected = source.identity['Manifest']['KernelCache']['Digest']
    need(hashlib.sha384(im4p).digest() == expected, 'KernelCache manifest digest mismatch')
    packed = im4p_payload(im4p)
    need(packed[:4] == b'bvx2','Expected LZFSE')
    raw = arm64_slice(lzfse.decompress(packed))
    digest = hashlib.sha256(raw).hexdigest()
    need(digest == CONFIG['kernel']['prelink']['kernelcache_sha256'], 'Wrong Mach-O hash')
    lines = set(re.findall(rb'Darwin Kernel Version [ -~]{10,240}',raw))
    need(len(lines)==1,'Ambiguous kernel build')
    banner = lines.pop().decode('ascii')
    need(banner.startswith('Darwin Kernel Version '+CONFIG['os']['darwin']+':') and
         banner.endswith('xnu-'+Q['shipped_kernel']), 'Unexpected Darwin kernel')
    return dict(product=source.config['product'],build=source.config['build'],banner=banner,
                kernelcache_sha256=digest,kernel_bytes=len(raw),im4p_sha384=expected.hex(),
                arch='arm64',format='MH_EXECUTE',full_ipsw_verified=False,volume_manifest=volumes,**prelink_metadata(raw))


def check_panic_adt(tree):
    # NX729J has no validated RAM carveout for a panic buffer. Keep the
    # missing-node return path until storage and RAM reservations are reviewed.
    need(not any(p.rsplit('/',1)[-1].split('@')[0] == 'pram' for p in tree),
         'unexpected panic memory node')
    need('embedded-panic-log-size' not in tree['/device-tree/chosen'],
         'unexpected panic memory size')


def check_generated(tree):
    # The IPSW template is not the generated normal-boot tree.
    check_image4_method(tree)
    chosen=tree['/device-tree/chosen']
    need(chosen.get('osenvironment')==b'main\0','missing normal OS environment')
    need(tree.get('/device-tree/defaults',{}).get('kern.maxvnodes')==struct.pack('<I',10000),
         'missing or malformed defaults.kern.maxvnodes')

SESSION_U32 = ('mix-n-match-prevention-status', 'certificate-production-status', 'effective-production-status-ap', 'certificate-security-mode', 'effective-security-mode-sep', 'effective-security-mode-ap', 'internal-use-only-unit', 'research-enabled', 'engineering-use-only-unit', 'factory-prerelease-global-trust', 'amfi-only-platform-code')
CH = '/device-tree/chosen'
MP = CH + '/manifest-properties'
WIDTHS = {(CH,k):4 for k in SESSION_U32}
WIDTHS.update({(CH,'boot-manifest-hash'):48,(MP,'BNCH'):48})
# NX729J static development bring-up session.  Reproduces the fixed
# boot-session inputs of xwsjjctz/UniXNU-NX769J ios-16.5-20F66 (commit
# 7d046fd19cb110eb4eb5c8f6ab669f04bbae7bee), which supplies fixed values
# because its non-Apple boot has no signed manifest chain.  This is a
# deliberate development bypass, not an authenticated Apple session.
STATIC_DEV_UNIQUE_CHIP_ID_HEX = '1'


class StaticSession:
    __slots__ = ('unique_chip_id_hex', 'fields')

    def __init__(self, fields):
        self.unique_chip_id_hex = STATIC_DEV_UNIQUE_CHIP_ID_HEX
        self.fields = fields


def _static_profile_fields(board):
    chosen = board.get('adt', {}).get('chosen', {})
    fields = {}
    for (path, key), width in WIDTHS.items():
        table = chosen if path == CH else chosen.get('manifest-properties', {})
        found = []
        for kind in ('u32', 'bytes'):
            values = table.get(kind, {})
            if isinstance(values, dict) and key in values:
                found.append((kind, values[key]))
        need(len(found) == 1, 'missing or ambiguous static session field: ' + key)
        kind, value = found[0]
        if kind == 'u32':
            need(type(value) is int and 0 <= value < (1 << 32),
                 'invalid static u32: ' + key)
            raw = struct.pack('<I', value)
        else:
            need(type(value) is str, 'invalid static bytes: ' + key)
            try:
                raw = bytes.fromhex(value)
            except ValueError as exc:
                raise ValueError('invalid static bytes: ' + key) from exc
        need(len(raw) == width, 'bad static session width: ' + key)
        fields[path, key] = raw
    return fields


def session_fields(tree):
    check_generated(tree)
    fields = {}
    for (path,key),width in WIDTHS.items():
        val = tree.get(path,{}).get(key)
        if val is None:
            need(key not in ('mix-n-match-prevention-status','boot-manifest-hash','BNCH'),
                 'missing session input: '+key)
            continue
        need(type(val) is bytes and len(val)==width,'bad session width: '+key)
        fields[path,key] = val
    return fields


def begin_session(board, kernel):
    from copy import deepcopy
    need(type(kernel) is bytes and bool(kernel), 'missing kernel for static session')
    cfg = deepcopy(board)
    need('manifest_properties' not in cfg.get('adt', {}), 'ambiguous manifest alias')
    need('manifest-properties' in cfg.get('adt', {}).get('chosen', {}),
         'static manifest-properties profile missing')
    fields = _static_profile_fields(cfg)
    return cfg, StaticSession(fields)


def require_session(tree, *, session=None, adt=None, kernel=None, cache=None):
    fields = session_fields(tree)
    need(type(session) is StaticSession, 'no static development session')
    need(all(type(x) is bytes and x for x in (adt, kernel, cache)), 'missing final payload')
    need(tree == read_apple(adt) and fields == dict(session.fields), 'session handoff mismatch')
    need(tree[CH].get('unique-chip-id') == struct.pack('<Q', int(session.unique_chip_id_hex, 16)),
         'session device mismatch')


def check_image4_method(tree):
    """20F66 expects an exact NUL-terminated string, not a prefix or padded value."""
    name = 'crypto-hash-method'
    method = CONFIG['adt']['chosen']['string'][name]
    need(method == 'sha2-384', 'unexpected 20F66 hash method')
    need(tree['/device-tree/chosen'].get(name) == method.encode('ascii') + b'\0',
         '20F66 /chosen/crypto-hash-method missing or malformed')


def read_apple(tree):
    import struct
    at=0
    nodes={}
    def take(size):
        nonlocal at
        if not 0<=size<=len(tree)-at:raise ValueError('bad size')
        off=at
        at+=size
        return tree[off:at]
    def walk(parent,depth):
        if depth>64:raise ValueError('bad depth')
        n,k=struct.unpack('<II',take(8))
        props={}
        for _ in range(n):
            name,size=struct.unpack('<32sI',take(36))
            name=name.split(b'\0',1)[0].decode()
            size&=0x7fffffff
            need(name not in props, 'duplicate ADT property: '+name)
            props[name]=take(size)
            take((-size)%4)
        path=parent+'/'+props.get('name',b'?').split(b'\0',1)[0].decode()
        need(path not in nodes,'duplicate ADT node: '+path)
        nodes[path]=props
        for i in range(k):walk(path,depth+1)
    walk('',0)
    if any(tree[at:]):raise ValueError('trailing bytes')
    return nodes

def check_tree(manifest, image, hardware, board):
    from unixnu import devicetree
    from unixnu.ipsw import im4p_payload
    import lzfse
    identity, = [item for item in plistlib.loads(manifest)['BuildIdentities']
                 if item['Info']['RestoreBehavior']=='Erase' and item['Info']['DeviceClass']==CONFIG['ipsw']['device_class']]
    need(hashlib.sha384(image).digest()==identity['Manifest']['DeviceTree']['Digest'],'DeviceTree digest')
    original=read_apple(lzfse.decompress(im4p_payload(image)))
    check_image4_method(original)
    for section,path in [('root','/device-tree'),('product','/device-tree/product')]:
        for key,string in CONFIG['adt'][section]['string'].items():
            need(original[path][key].split(b'\0')[0]==string.encode(), 'Apple DT '+key)
    previous=json.loads((HERE.parents[1]/'docs/host.json').read_bytes())
    need(hashlib.sha256(hardware.read_bytes()).hexdigest()==previous['dtb_sha256'],'unexpected board DTB')
    # OS identity from the selected IPSW, I/O solely from NX729J. No deployable ADT is written.
    fixture=devicetree.generate(hardware,board,unique_chip_id='1')
    tree=read_apple(fixture)
    check_generated(tree)
    chosen=tree['/device-tree/chosen']
    need(chosen['chip-id']==struct.pack('<I',519) and 'root-matching' not in chosen,'stale ADT')
    root=tree['/device-tree']
    need(root['compatible'].split(b'\0')[:3]==[CONFIG['adt']['root']['string']['compatible'].encode(),b'nubia,nx729j',b'qcom,sm8550'],'wrong hardware')
    need(root['model']==CONFIG['ipsw']['product'].encode()+b'\0','wrong model')
    for key in CONFIG['adt']['product']['string']:
        need(tree['/device-tree/product'][key]==original['/device-tree/product'][key],key)
    for key,value in CONFIG['adt']['product']['u32'].items():
        need(tree['/device-tree/product'][key]==original['/device-tree/product'][key]==struct.pack('<I',value),key)
    need(not any(x in fixture for x in (b'J120AP',b'iPad7,1',b'iPad Pro')),'stale iPad identity')
    cpus=[v for path,v in tree.items() if path.startswith('/device-tree/cpus/')]
    need([struct.unpack('<I',v['reg'])[0] for v in cpus]==[i*256 for i in range(8)],'MPIDR')
    need(all(struct.unpack('<I',c['timebase-frequency'])[0]==19200000 for c in cpus),'timebase')
    need(tree['/device-tree/psci']['method'].rstrip(bytes(1))==b'smc','PSCI')
    check_panic_adt(tree)
    io=tree['/device-tree/arm-io']
    base=struct.unpack('<QQQ',io['ranges'])[1]
    a,n,b,m=struct.unpack('<QQQQ',tree['/device-tree/arm-io/intc']['reg'])
    need((base+a,n,base+b,m)==(0x17100000,65536,0x17180000,0x200000),'GIC')
    return dict(apple_dt_digest_ok=True,fixture_adt_bytes=len(fixture),cpu_count=len(cpus),
                chosen_hash_method_matches_20f66=True,
                gic_verified=True,panic_ram_reserved=False,firmware_tree_replaced=False,device_verified=False)


def stage_cpu(u,probe):
    """Apply the native-only component overlay in a fresh device-local checkout."""
    source=u/'drivers/ArmCpu'
    dest=probe/'drivers/ArmCpu'
    pin=json.loads((HERE.parents[1]/'docs/pins.json').read_bytes())['modules']['ArmCpu']
    need(not dest.exists() and git(source,'rev-parse','HEAD').decode().strip()==pin,'ArmCpu input')
    dest.parent.mkdir(parents=True,exist_ok=True)
    git(source,'clone','-q','--no-hardlinks','--no-checkout','.',str(dest.resolve()))
    git(dest,'config','core.autocrlf','false')
    git(dest,'checkout','-q','--detach',pin)
    git(dest,'apply','--check',str(HERE/'armcpu-no-board-pm.patch'))
    git(dest,'apply',str(HERE/'armcpu-no-board-pm.patch'))
    need(git(dest,'diff','--name-only').splitlines()==[b'ArmCpu.cpp'],'unexpected driver changes')
    return dest


def check_cpu(u,x):
    driver=git(u/'drivers/ArmCpu','show','HEAD:ArmCpu.cpp').decode()
    header=git(x,'show','HEAD:osfmk/arm/machine_routines.h').decode()
    body=header.split('struct ml_processor_info {',1)[1].split('};',1)[0]
    fields=sorted(set(re.findall(r'\binfo\.(\w+)\s*=',driver)))
    need(len(fields)==7 and all(re.search(r'\b'+key+r'\s*;',body) for key in fields),'CPU fields')
    register=re.search(r'kern_return_t ml_processor_register\(([^;]+)\);',header)
    need(register and len(register[1].split(','))==4 and
         driver.count('ml_processor_register (&info, &machProcessor, &ipi_handler, &pmi)')==2,'registration arity')
    need('void (*processor_idle_t)(cpu_id_t cpu_id, boolean_t enter, uint64_t *new_timeout_ticks)' in header
         and 'void idleNotify (cpu_id_t cpu, boolean_t enter, uint64_t *timeout)' in driver,'idle signature')
    need('start.o_SFLAGS_ADD=-DXNU_NATIVE_ARCH_TIMER=$NATIVE_ARCH_TIMER' in
         (u/'scripts/build-xnu-4k-baseline.sh').read_text(),'timer flag')
    for name in ('iokit/DriverKit/IORPC.h','iokit/DriverKit/crypto/aes.h','EXTERNAL_HEADERS/TrustCache/API.h'):
        need(git(x,'ls-tree','HEAD','--',name),'missing header '+name)
    weak=['arm64_platform_sleep_hook','arm64_platform_idle_enter_hook','arm64_platform_idle_resume_hook',
          'native_legacy_panel_off','native_external_display_active','sheng_system_sleeping',
          'sheng_sched_has_active_gpu_render']
    for name in weak:
        need(re.search(r'\b'+name+r'\b[^;]*weak_import',driver),'optional input '+name)
    with tempfile.TemporaryDirectory() as tmp:
        dest=stage_cpu(u,Path(tmp))
        data=(dest/'ArmCpu.cpp').read_bytes()
        text=data.decode()
        prefix=('// 20F66 native probe: no board sleep/idle callbacks or display/GPU state providers.\n'
                '#define ARMCPU_BOARD_PM_HOOKS 0\n')
        need(text.count(prefix)==1,'board power policy')
        text=text.replace(prefix,'')
        guard=r'^#if ARMCPU_BOARD_PM_HOOKS\n(.*?)^#endif /\* ARMCPU_BOARD_PM_HOOKS \*/\n'
        enabled,n=re.subn(guard,r'\1',text,flags=re.M|re.S)
        need(n==5 and enabled.replace('armcpuPlatformSleep (boolean_t bootCpu) __attribute__((unused));',
                                      'armcpuPlatformSleep (boolean_t bootCpu);')==driver,'unexpected ArmCpu drift')
        off=re.sub(r'//[^\n]*','',re.sub(guard,'',text,flags=re.M|re.S))
        need(not any(name in off for name in weak+['gSleepEnabled = true','gPsciIdleInstalled = true']),
             'optional provider still referenced')
        for marker in ('ml_processor_register (&info,','prepareGic ()','psciConduit (&hvc)','&ArmCpu::idleNotify'):
            need(off.count(marker)==driver.count(marker)>0,'CPU path changed: '+marker)
    return dict(cpu_fields=fields,registration_args=4,optional_idle_dependencies=weak,
                armcpu_probe_sha256=hashlib.sha256(data).hexdigest(),board_pm_hooks=False,
                driver_link_tested=False)


def check_patches(u,x):
    need(git(x,'rev-parse','HEAD').decode().strip() == CONFIG['os']['xnu_revision'],'XNU candidate mismatch')
    series = (u/'profiles/arch/arm64/patches/xnu/series').read_text().splitlines()
    upstream = {Path(line).stem:u/'patches/xnu'/Path(line).name
                for line in series if Path(line).stem in SAMPLE}
    need(list(upstream)==SAMPLE,'Unexpected patch order')
    files = {'osfmk/kern/task.c','osfmk/kern/task.h',RECORD_RULE,JIT_HEADER,JIT_SOURCE,*KPC_FILES,*RPC_HEADERS,RPC_SERVER,'bsd/sys/uio_internal.h','makedefs/MakeInc.def','config/MASTER.arm64.bcm2837','pexpert/pexpert/arm64/BCM2837.h'}
    files.update(re.findall(r'^(?:--- a/|\+\+\+ b/)([^\s]+)',USB_PATCH.read_text(),re.M))
    kit=u/'kits/XnuPrelink'
    files.add('libkern/crypto/register_crypto.c')
    files.update(('libkern/img4/interface.c','libkern/amfi/amfi.c','pexpert/gen/device_tree.c'))
    files.add('osfmk/console/video_console.c')
    files.update(('osfmk/kern/startup.c','libsa/bootstrap.cpp','iokit/bsddev/IOKitBSDInit.cpp'))
    sparse=kit/'patches'/SPARSE
    for patch in [*upstream.values(),sparse]:
        data = patch.read_bytes().replace(b'\r\n',b'\n')
        base_repo=kit if patch==sparse else u
        need(data == git(base_repo,'show','HEAD:'+patch.relative_to(base_repo).as_posix()), 'Not pristine: '+patch.name)
        files.update(re.findall(r'^(?:--- a/|\+\+\+ b/)([^\s]+)',data.decode(),re.M))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name in files:
            need(not Path(name).is_absolute() and '..' not in Path(name).parts,'bad filename')
            if not git(x,'ls-tree','HEAD','--',name):
                continue
            dst = root/name
            dst.parent.mkdir(parents=True,exist_ok=True)
            dst.write_bytes(git(x,'show','HEAD:'+name))
        def apply(patch,check):
            flags = ['--check'] if check else []
            return subprocess.run(['git','apply','--no-index',*flags,str(patch)],
                                  cwd=root, capture_output=True).returncode == 0
        base = {name:apply(p,True) for name,p in upstream.items()}
        group = []
        for name, path in upstream.items():
            if name in REPLACED:
                path = HERE/(name+'-8796.patch')
            need(apply(path,True) and apply(path,False),'Failed ordered sample: '+name)
            group.append(path.stem)
        makefile=root/'makedefs/MakeInc.def'
        original=makefile.read_bytes().splitlines(keepends=True)
        obsolete=b'-enable-trivial-auto-var-init-zero-knowing-it-will-be-removed-from-clang'
        need(sum(obsolete in line for line in original)==1,'unexpected Clang legacy option')
        need(apply(CLANG_PATCH,True) and apply(CLANG_PATCH,False),'Clang compatibility patch')
        updated=makefile.read_bytes()
        need(updated==b''.join(line for line in original if obsolete not in line)
             and b'-ftrivial-auto-var-init=zero' in updated,'changed zero initialization')
        group.append(CLANG_PATCH.stem)
        uio=root/'bsd/sys/uio_internal.h'
        before=uio.read_bytes()
        need(apply(UIO_PATCH,True) and apply(UIO_PATCH,False),'UIO stack alignment')
        after=uio.read_bytes()
        need(after.count(b'#define uio_stackbuf_t _Alignas(union iovecs) char')==1
             and b'typedef char __attribute__((aligned(_Alignof(union iovecs))))' not in after,
             'stack buffer must align the array, not individual bytes')
        old_decl=b'typedef char __attribute__((aligned(_Alignof(union iovecs)))) uio_stackbuf_t;'
        new_decl=(b'/* Align each buffer object, not each byte in the array. */\n'
                  b'#define uio_stackbuf_t _Alignas(union iovecs) char')
        need(before.replace(b'\r\n',b'\n').replace(old_decl,new_decl)==after.replace(b'\r\n',b'\n'),
             'unexpected UIO layout change')
        group.append(UIO_PATCH.stem)
        for path in (*RPC_HEADERS,RPC_SERVER):
            need((root/path).read_bytes()==git(x,'show','HEAD:'+path),'modified RPC input: '+path)
        headers=[(root/k).read_bytes() for k in RPC_HEADERS]
        need(headers[0]==headers[1] and b'kernelContent' not in headers[0],'unexpected IORPC definition')
        layout=' '.join(headers[0].decode().split('struct IORPC {',1)[1].split('};',1)[0].split())
        need(layout=='IORPCMessageMach * message; IORPCMessageMach * reply; uint32_t sendSize; uint32_t replySize;',
             'unexpected original IORPC layout')
        need(b'const IORPC rpc' in headers[0],'review IORPC dispatch convention')
        task_src=root/'osfmk/kern/task.c'
        before_task=task_src.read_text()
        before_kpc = [(root/k).read_text() for k in KPC_FILES]
        need(apply(KPC_PATCH,True) and apply(KPC_PATCH,False),'KPERF without KPC')
        # Compare only the new conditional sections; do not interpret other C macros.
        for k,original in zip(KPC_FILES,before_kpc):
            updated=(root/k).read_text()
            guard=r'^#if KPC /\* hardware counters \*/\n(.*?)^#endif /\* KPC \*/\n'
            reject=r'^#if !KPC\n(.*?)^#endif /\* !KPC \*/\n\n'
            def select(text,enabled):
                text=re.sub(reject,'' if enabled else r'\1',text,flags=re.M|re.S)
                return re.sub(guard,r'\1' if enabled else '',text,flags=re.M|re.S)
            need(select(updated,True)==original,'KPC-enabled path drift: '+k)
            off=select(updated,False)
            need(not re.search(r'\bkpc_\w+|kpcdata|kperf_kpc_\w+_(?:sample|log)',off),
                 'unguarded KPC use: '+k)
            if k.endswith('kperf_kpc.h'):
                need('counterv[' not in off and 'configv[' not in off,'KPC arrays exposed')
            if k.endswith('kperf_kpc.c'):
                need('kperf_thread_ast_handler(thread);' in off and 'thread->kperf_ast = 0;' in off,
                     'missing ordinary kperf AST')
            if k.endswith('/action.c'):
                need('SAMPLER_PMC_THREAD | SAMPLER_PMC_CPU | SAMPLER_PMC_CONFIG' in off
                     and 'return ENOTSUP;' in off,'unsupported hardware samplers')
        init='\tnew_task->t_kpc = 0;\n'
        guarded='#if KPC\n'+init+'#endif /* KPC */\n'
        need(before_task.count(init)==1 and task_src.read_text()==before_task.replace(init,guarded),
             'task KPC initialization must match the optional field')
        need(re.search(r'(?m)^#if KPC\n#define TASK_KPC_FORCED_ALL_CTRS[^\n]*\n\s*uint32_t t_kpc;[^\n]*\n#endif',
                       (root/'osfmk/kern/task.h').read_text()),'unexpected task.h KPC layout')
        group.append(KPC_PATCH.stem)
        rulefile=root/RECORD_RULE
        pristine=rulefile.read_text()
        need(apply(RECORD_PATCH,True) and apply(RECORD_PATCH,False),'compile record rules')
        rules=rulefile.read_text()
        flagged=[line.split('=',1)[0] for line in rules.splitlines() if '-MJ' in line]
        need(flagged==['S_RULE_1A','C_RULE_1A','P_RULE_1A'] and
             rules.count(' -MJ $@.json ')==3 and rules.replace(' -MJ $@.json','')==pristine,
             'expect one compile record per assembly, C and C++ object')
        group.append(RECORD_PATCH.stem)
        header,source=root/JIT_HEADER,root/JIT_SOURCE
        old_header,old_source=header.read_text(),source.read_text()
        need(apply(JIT_PATCH,True) and apply(JIT_PATCH,False),'libpthread 519 JIT callback')
        slot=('\t/* reclaimable after rdar://81291169 */\n'
              '\tbool (*proc_get_pthread_jit_allowlist)(struct proc *t);')
        replacement='\tbool (*proc_get_jit_entitled)(struct proc *t);'
        need(old_header.count(slot)==1 and header.read_text()==old_header.replace(slot,replacement),
             'change only the reclaimed callback; keep signature, offset and allowlist2')
        shim=('static bool\nproc_get_jit_entitled(struct proc *t)\n{\n'
              '\ttask_t task = proc_task(t);\n\tif (!task) {\n\t\treturn false;\n\t}\n\n'
              '\tpmap_t pmap = get_task_pmap(task);\n\treturn pmap_get_jit_entitled(pmap);\n}')
        expected,n=re.subn(r'static bool\nold_proc_get_pthread_jit_allowlist\(struct proc \*t\)\n\{.*?\n\}',
                           lambda _:shim,old_source,flags=re.S)
        old_entry='.proc_get_pthread_jit_allowlist = old_proc_get_pthread_jit_allowlist,'
        new_entry='.proc_get_jit_entitled = proc_get_jit_entitled,'
        need(n==1 and expected.count(old_entry)==1 and
             '.proc_get_pthread_jit_allowlist2 = proc_get_pthread_jit_allowlist,' in expected and
             source.read_text()==expected.replace(old_entry,new_entry),'unexpected JIT entitlement shim')
        group.append(JIT_PATCH.stem)
        # Keep per-object overrides (notably the prelinked -U) after the common flags.
        before=makefile.read_text()
        need(apply(FLAGS_PATCH,True) and apply(FLAGS_PATCH,False),'CFLAGS_EXTRA backport')
        original='\t\t  $(BOUND_CHECKS_DEFINES) \\\n\t\t  $(DEFINES)\n'
        extended=original[:-1]+' \\\n\t\t  $(CFLAGS_EXTRA)\n'
        need(before.count(original)==1 and makefile.read_text()==before.replace(original,extended),
             'only append extra flags to CFLAGS')
        build=(u/'scripts/build-xnu-4k-baseline.sh').read_text()
        need('CFLAGS_EXTRA="$EXTRA_CFLAGS"' in build and
             'EXTRA_CFLAGS="$EXTRA_CFLAGS -DXNU_SOURCE_CORECRYPTO14=1"' in build and
             'prng_random.o_CFLAGS_ADD=-UXNU_SOURCE_CORECRYPTO14' in build,
             'unexpected provider flags in build recipe')
        for rule in ('C_RULE_1A=', 'P_RULE_1A='):
            command=next(line for line in rules.splitlines() if line.startswith(rule))
            need(command.index('${CFLAGS}')<command.index('${$@_CFLAGS_ADD}'),'object flags must come last')
        group.append(FLAGS_PATCH.stem)
        need(apply(USB_PATCH,True) and apply(USB_PATCH,False),'USB console hooks for 8796.121.2')
        group.append(USB_PATCH.stem)
        # Use Git LF bytes on Windows just like the clean macOS kit checkout.
        sparse=root/SPARSE
        sparse.write_bytes(git(kit,'show','HEAD:patches/'+SPARSE))
        need(apply(sparse,True) and apply(sparse,False),'XnuPrelink sparse index')
        kalloc=(root/'osfmk/kern/kalloc.c').read_text()
        need('kalloc_sparse_prelink_index_version = 1;' in kalloc and
             'invalid sparse prelink index' in kalloc and 'malformed sparse component header' in kalloc,
             'sparse index validation missing')
        group.append(sparse.stem)
        need(apply(ORDER_PATCH,True) and apply(ORDER_PATCH,False),'45H startup order diagnostics')
        group.append(ORDER_PATCH.stem)
        regfile = root/'libkern/crypto/register_crypto.c'
        pristine_reg = regfile.read_bytes()
        need(hashlib.sha256(REG_PATCH.read_bytes().replace(b'\r\n', b'\n')).hexdigest() == 'b6ea4c619bd362bd3a4d27e65570aa9605e7f8c65d3c14855a580e61d1517e4c', '45I patch digest')
        need(apply(REG_PATCH,True) and apply(REG_PATCH,False), '45I registration status')
        reg = regfile.read_bytes().replace(b'\r\n', b'\n').splitlines(True)
        need(sum(b'NX729J 45I REG' in line for line in reg)==3 and
             b''.join(line for line in reg if b'NX729J 45I REG' not in line)==pristine_reg,
             '45I diagnostics changed registration logic')
        group.append(REG_PATCH.stem)
        tracefile = root/'libkern/c++/OSKext.cpp'
        lifetime = LIFETIME_PATCH.read_bytes().replace(b'\r\n', b'\n')
        need(hashlib.sha256(lifetime).hexdigest() == '456191cc7d555691b0de9109d0efa20118653d8eab1e354df294835b71fc6ed0', '45J patch digest')
        need(not any(x.startswith(b"-") and not x.startswith(b"--- a/") for x in lifetime.splitlines()),
             '45J must be additive')
        prior = [f.read_bytes() for f in (regfile,tracefile)]
        need(apply(LIFETIME_PATCH,True) and apply(LIFETIME_PATCH,False), '45J lifetime observations')
        need(b'NX729J 45J REG %c calls=%u ready=%d set=%d same=%d' in regfile.read_bytes()
             and all(tracefile.read_bytes().count(call)==1 for call in
                     (b"nx729j_45j_snapshot('C');", b"nx729j_45j_snapshot('I');")), '45J observation sites')
        subprocess.run(['git','apply','--no-index','--reverse',str(LIFETIME_PATCH)],cwd=root,check=True)
        need(prior==[f.read_bytes() for f in (regfile,tracefile)], '45J rollback mismatch')
        need(apply(LIFETIME_PATCH,False), '45J reapply')
        group.append(LIFETIME_PATCH.stem)
        screen = SCREEN_PATCH.read_bytes().replace(b'\r\n', b'\n')
        need(hashlib.sha256(screen).hexdigest() == 'd7da752cf17a495f551373abd938cae165ff49ab8c5c8764c9be713f0d828e0f', '45K patch digest')
        need(not any(x.startswith(b"-") and not x.startswith(b"--- a/") for x in screen.splitlines()), '45K additive only')
        paths45k = [root/'osfmk/kern/debug.c', root/'osfmk/kern/startup.c', tracefile]
        prior45k = [f.read_bytes() for f in paths45k]
        need(apply(SCREEN_PATCH,True) and apply(SCREEN_PATCH,False),'45K screen')
        need(paths45k[0].read_bytes().count(b'nx45k_emit();') == 2 and
             paths45k[1].read_bytes().count(b'45K SCREEN ACTIVE') == 1 and
             tracefile.read_bytes().count(b'nx45k_record_kext(name, event, status);') == 1, '45K call sites')
        subprocess.run(['git','apply','--no-index','--reverse',str(SCREEN_PATCH)],cwd=root,check=True)
        need(prior45k==[f.read_bytes() for f in paths45k],'45K rollback changed sources')
        need(apply(SCREEN_PATCH,False),'45K reapply')
        group.append(SCREEN_PATCH.stem)
        observer = ADT_OBSERVER.read_bytes().replace(b'\r\n', b'\n')
        need(hashlib.sha256(observer).hexdigest() == '813ff41608a17533ba3833e60b76b6b07b74412603e4c94893b70cfb0acc49e2', '45O observer digest')
        need(not any(line.startswith(b'-') and not line.startswith(b'--- a/') for line in observer.splitlines()), '45O additive only')
        prior45o = tracefile.read_bytes()
        need(apply(ADT_OBSERVER, True) and apply(ADT_OBSERVER, False), '45O apply')
        observed = tracefile.read_bytes()
        need(observed.replace(b'\r\n', b'\n').count(b"nx729j_45j_snapshot('I');\n\t\tnx45o_report_adt();") == 1 and
             observed.count(b'NX729J 45O DT ') == 1, '45O entry marker')
        subprocess.run(['git','apply','--no-index','--reverse',str(ADT_OBSERVER)],cwd=root,check=True)
        need(tracefile.read_bytes() == prior45o, '45O rollback')
        need(apply(ADT_OBSERVER, False) and tracefile.read_bytes() == observed, '45O reapply')
        group.append(ADT_OBSERVER.stem)
        chosen = CHOSEN538.read_bytes().replace(b'\r\n', b'\n')
        need(hashlib.sha256(chosen).hexdigest() == '8706c7db4290d4f859661d3d7a6879d25d7ae77ccd224c8aaa0dfe49d3bb3b2b', '538 probe digest')
        need(not any(line.startswith(b'-') and not line.startswith(b'--- a/') for line in chosen.splitlines()),'538 additive')
        r5_paths = [tracefile, root/'libkern/img4/interface.c', root/'libkern/amfi/amfi.c', root/'pexpert/gen/device_tree.c']
        r5_prior = [p.read_bytes() for p in r5_paths]
        need(apply(CHOSEN538, True) and apply(CHOSEN538, False),'538 apply')
        r5_after = [p.read_bytes() for p in r5_paths]
        need(r5_after[0].count(b'NX729J 538R5 TC ') == r5_after[0].count(b'NX729J 538R5 DT ') == 1 and
             r5_after[1].count(b'NX729J 538R5 REG img4 stored') == 1 and
             r5_after[2].count(b'NX729J 538R5 REG amfi stored') == 1, 'R5 observer sites')
        post538 = tracefile.read_bytes()
        need(post538.count(b'NX729J 538 ADT ') == 1 and post538.count(b'NX729J 45O DT ') == 1,'538 markers')
        subprocess.run(['git','apply','--no-index','--reverse',str(CHOSEN538)],cwd=root,check=True)
        need(tracefile.read_bytes() == observed,'538 rollback')
        need([p.read_bytes() for p in r5_paths] == r5_prior, 'R5 rollback')
        need(apply(CHOSEN538, False) and tracefile.read_bytes() == post538,'538 reapply')
        need([p.read_bytes() for p in r5_paths] == r5_after, 'R5 reapply')
        group.append(CHOSEN538.stem)
        inset = INSET_PATCH.read_bytes().replace(b'\r\n', b'\n')
        need(hashlib.sha256(inset).hexdigest() == '69370efe65c18133833d055c60d40c1ebe8cd9510581c03999bd7d4596574fee', '45P console digest')
        console = root/'osfmk/console/video_console.c'
        prior45p = console.read_bytes()
        need(apply(INSET_PATCH, True) and apply(INSET_PATCH, False), '45P apply')
        adjusted = console.read_bytes()
        need(adjusted.count(b'nx45p_map_cell(&xx, yy)') == 2 and
             adjusted.count(b'vinfo.v_columns -= NX45P_LEFT + NX45P_RIGHT;') == 1, '45P glyph/cursor/grid')
        subprocess.run(['git','apply','--no-index','--reverse',str(INSET_PATCH)],cwd=root,check=True)
        need(console.read_bytes().replace(b'\r\n', b'\n') == prior45p, '45P rollback')
        need(apply(INSET_PATCH, False) and console.read_bytes() == adjusted, '45P reapply')
        group.append(INSET_PATCH.stem)
        snap = SNAPSHOT_PATCH.read_bytes().replace(b'\r\n',b'\n')
        need(hashlib.sha256(snap).hexdigest() == '14aacb6c83b836be074bbd4165c407608b2406a0dfb1cdba7c80782d2e1a0bd0','45R patch drift')
        debug = root/'osfmk/kern/debug.c'
        prior = debug.read_bytes().replace(b'\r\n',b'\n')
        need(apply(SNAPSHOT_PATCH,True) and apply(SNAPSHOT_PATCH,False),'45R apply')
        post = debug.read_bytes().replace(b'\r\n',b'\n')
        need(post.count(b'nx45r_emit(nx45r_stop);') == 1 and post.count(b'nx45k_emit();') == 2,'45R markers')
        subprocess.run(['git','apply','--no-index','--reverse',str(SNAPSHOT_PATCH)],cwd=root,check=True)
        need(debug.read_bytes().replace(b'\r\n',b'\n')==prior,'45R rollback')
        need(apply(SNAPSHOT_PATCH,False) and debug.read_bytes().replace(b'\r\n',b'\n')==post,'45R reapply')
        group.append(SNAPSHOT_PATCH.stem)
        provider=(root/'osfmk/prng/prng_random.c').read_text()
        need(provider.count('STARTUP(EARLY_BOOT, STARTUP_RANK_FIRST, source_corecrypto14_bootstrap);')==1
             and 'source_corecrypto14_status = corecrypto_kext_start(&info, NULL);' in provider
             and 'if (source_corecrypto14_status != KERN_SUCCESS)' in provider,
             'missing early source provider registration or failure check')
        pthread=(root/'bsd/kern/source_pthread_bootstrap.c').read_text()
        need('pthread_start(&info, NULL)' in pthread and
             'STARTUP(EARLY_BOOT, STARTUP_RANK_SECOND, source_pthread_bootstrap);' in pthread,
             'missing source pthread registration unit')
        pmap=(root/'osfmk/arm/pmap/pmap.c').read_text()
        for unit,flag in [('sart','XNU_MONITOR_ANS2_SART'),('uat','XNU_MONITOR_UAT_PPL')]:
            for line in (f'#include <arm64/ppl/{unit}.h>',f'\t{unit}_bootstrap();'):
                need(pmap.count(line)==1 and f'#if {flag}\n{line}\n#endif' in pmap,
                     f'unexpected {unit} bootstrap guard: {line}')
        start=(root/'osfmk/arm64/start.s').read_text()
        need('!XNU_NATIVE_ARCH_TIMER' in start and '#if defined(APPLE_ARM64_ARCH_FAMILY)\n#include <arm64/tunables/tunables.s>' in start,'startup guards')
        pe=(root/'pexpert/arm/pe_init.c').read_text()
        need('defined(PLATFORM_PANIC_LOG_PADDR) && !(defined(XNU_DT_PANIC_REGION) && XNU_DT_PANIC_REGION)' in pe
             and 'SecureDTLookupEntry(0, "pram", &entry)' in pe
             and 'panic_region_length[0] > reg_prop[1]' in pe and 'if (!gPanicBase)' in pe,
             'expected validated device-tree panic region selection')
        machine=(root/'config/MASTER.arm64.bcm2837').read_text()
        need('nos_arm_asm nos_arm_pmap' in machine and 'config_serial_kdp kperf ]' in machine and 'kperf kpc' not in machine,'machine options')
        rule = '$(TARGET)/$(KERNEL_FILE_NAME).unstripped: $(XNU_EXTERNAL_KERNEL_ARCHIVES)'
        need((root/'makedefs/MakeInc.kernel').read_text().count(rule)==1,'Bad relink rule')
        need((root/'config/MASTER.arm64.bcm2837').is_file() and
             (root/'pexpert/pexpert/arm64/BCM2837.h').is_file(),'Missing prior BCM2837 support')
    return dict(public_xnu_candidate=CONFIG['os']['xnu_version'],source_matches_shipped_version=False,
                independently_applicable=base,ordered_apply_only=group,zero_init_preserved=True,
                cflags_extra_rule_checked=True,source_provider_registration_checked=True,pthread_jit_slot_checked=True,compile_record_rules=flagged,kperf=True,kpc=False,task_kpc_init_guarded=True,iorpc_arm64_sizes=dict(original=24,kernel=24,nonkernel=24),prelinked_abi_verified=False)


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    for name in ('unixnu','xnu','soc','manifest','kernelcache','device-tree','hardware'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--report',type=Path)
    args=parser.parse_args()
    u=args.unixnu.resolve()
    need(git(u,'rev-parse','HEAD').decode().strip()==Q['unixnu_revision'],'Wrong upstream')
    sys.path.insert(0,str(u/'scripts'))
    kit = u/'kits/XnuPrelink'
    pins=json.loads((HERE.parents[1]/'docs/pins.json').read_bytes())['modules']
    for path,key in ((kit,'XnuPrelink'),(args.soc,'sm8550'),(u/'drivers/ArmCpu','ArmCpu')):
        need(git(path,'rev-parse','HEAD').decode().strip()==pins[key],key+' revision')
    sys.path.insert(0,str(kit))
    board,env=resolve_board(u,args.soc.resolve())
    m,k=args.manifest.read_bytes(),args.kernelcache.read_bytes()
    result=verify_cache(m,k)
    for bad_m,bad_k in ((m[:-1],k),(m,k[:-1])):
        try:
            verify_cache(bad_m,bad_k)
        except ValueError:
            continue
        raise RuntimeError('Truncated data passed')
    result.update(check_tree(m,args.device_tree.read_bytes(),args.hardware,board))
    result.update(check_patches(u,args.xnu.resolve()))
    result.update(check_cpu(u,args.xnu.resolve()))
    result.update(profile=env,fat_negative_tests=test_fat(),truncation_tests=2,compiled=False,device_boot_tested=False)
    output=json.dumps(result,indent=2)+'\n'
    print(output)
    if args.report:
        args.report.write_bytes(output.encode())
