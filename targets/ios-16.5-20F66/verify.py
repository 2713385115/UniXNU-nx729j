"""Read-only OS source qualification. No provisioning or board changes."""
import argparse, hashlib, json, plistlib, re, struct, subprocess, sys, tempfile, tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = tomllib.loads((HERE/'profile.toml.in').read_text(encoding='utf-8'))
Q = CONFIG['qualification']
SAMPLE = ['bcm2837-machine-config', 'local-availability', 'cxx-flag-dependencies', 'external-archive-dependencies', 'apple-only-cpu-tunables', 'non-apple-cache-monitor', 'native-4k-bootstrap-capacity', 'native-dt-panic-region', 'no-apple-cpu-counters', 'arm64-aff2-mpidr-and-16cpus']


def need(ok, message):
    if not ok:
        raise ValueError(message)


def git(repo, *args):
    return subprocess.check_output(['git','-C',str(repo),*args])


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
    expected = source.identity['Manifest']['KernelCache']['Digest']
    need(hashlib.sha384(im4p).digest() == expected, 'KernelCache manifest digest mismatch')
    packed = im4p_payload(im4p)
    need(packed[:4] == b'bvx2','Expected LZFSE')
    raw = lzfse.decompress(packed)
    digest = hashlib.sha256(raw).hexdigest()
    need(digest == CONFIG['kernel']['prelink']['kernelcache_sha256'], 'Wrong Mach-O hash')
    magic,cpu,subtype,kind = struct.unpack_from('<4I',raw)
    need((magic,cpu,subtype&0xffffff,kind)==(0xfeedfacf,0x100000c,2,12), 'Not arm64e MH_FILESET')
    lines = set(re.findall(rb'Darwin Kernel Version [ -~]{10,240}',raw))
    need(len(lines)==1,'Ambiguous kernel build')
    banner = lines.pop().decode('ascii')
    need(banner.startswith('Darwin Kernel Version '+CONFIG['os']['darwin']+':') and
         banner.endswith('xnu-'+Q['shipped_kernel']), 'Unexpected Darwin kernel')
    return dict(product=source.config['product'],build=source.config['build'],banner=banner,
                kernelcache_sha256=digest,kernel_bytes=len(raw),im4p_sha384=expected.hex(),
                arch='arm64e',full_ipsw_verified=False)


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
            props[name]=take(size)
            take((-size)%4)
        path=parent+'/'+props.get('name',b'?').split(b'\0',1)[0].decode()
        nodes[path]=props
        for i in range(k):walk(path,depth+1)
    walk('',0)
    if any(tree[at:]):raise ValueError('trailing bytes')
    return nodes

def check_tree(manifest, image, hardware):
    from unixnu import devicetree
    from unixnu.ipsw import im4p_payload
    import lzfse
    identity, = [item for item in plistlib.loads(manifest)['BuildIdentities']
                 if item['Info']['RestoreBehavior']=='Erase' and item['Info']['DeviceClass']=='d74ap']
    need(hashlib.sha384(image).digest()==identity['Manifest']['DeviceTree']['Digest'],'DeviceTree digest')
    original=read_apple(lzfse.decompress(im4p_payload(image)))
    for section,path in [('root','/device-tree'),('product','/device-tree/product')]:
        for key,string in CONFIG['adt'][section]['string'].items():
            need(original[path][key].split(b'\0')[0]==string.encode(), 'Apple DT '+key)
    previous=json.loads((HERE.parents[1]/'docs/host.json').read_bytes())
    need(hashlib.sha256(hardware.read_bytes()).hexdigest()==previous['dtb_sha256'],'unexpected board DTB')
    # OS identity from D74AP, I/O solely from NX729J. No deployable ADT is written.
    fixture=devicetree.generate(hardware,CONFIG)
    tree=read_apple(fixture)
    root=tree['/device-tree']
    need(root['compatible'].split(b'\0')[:3]==[b'D74AP',b'nubia,nx729j',b'qcom,sm8550'],'wrong hardware')
    need(root['model']==b'iPhone15,3\0','wrong model')
    for key in CONFIG['adt']['product']['string']:
        need(tree['/device-tree/product'][key]==original['/device-tree/product'][key],key)
    need(not any(x in fixture for x in (b'J120AP',b'iPad7,1',b'iPad Pro')),'stale iPad identity')
    cpus=[v for path,v in tree.items() if path.startswith('/device-tree/cpus/')]
    need([struct.unpack('<I',v['reg'])[0] for v in cpus]==[i*256 for i in range(8)],'MPIDR')
    io=tree['/device-tree/arm-io']
    base=struct.unpack('<QQQ',io['ranges'])[1]
    a,n,b,m=struct.unpack('<QQQQ',tree['/device-tree/arm-io/intc']['reg'])
    need((base+a,n,base+b,m)==(0x17100000,65536,0x17180000,0x200000),'GIC')
    return dict(apple_dt_digest_ok=True,fixture_adt_bytes=len(fixture),cpu_count=len(cpus),
                gic_verified=True,firmware_tree_replaced=False,device_verified=False)


def check_patches(u,x):
    need(git(x,'rev-parse','HEAD').decode().strip() == CONFIG['os']['xnu_revision'],'XNU candidate mismatch')
    series = (u/'profiles/arch/arm64e/patches/xnu/series').read_text().splitlines()
    upstream = {Path(line).stem:u/'patches/xnu-12377'/Path(line).name
                for line in series if Path(line).stem in SAMPLE}
    need(list(upstream)==SAMPLE,'Unexpected patch order')
    replacement = HERE/'external-archive-dependencies-8796.patch'
    files = {'config/MASTER.arm64.bcm2837','pexpert/pexpert/arm64/BCM2837.h'}
    for patch in upstream.values():
        data = patch.read_bytes()
        need(data == git(u,'show','HEAD:'+patch.relative_to(u).as_posix()), 'Not pristine: '+patch.name)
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
        group = ['local-availability','cxx-flag-dependencies','external-archive-dependencies-8796',
                 'native-4k-bootstrap-capacity','native-dt-panic-region']
        for name in group:
            path = upstream.get(name,replacement)
            need(apply(path,True) and apply(path,False),'Failed ordered sample: '+name)
        rule = '$(TARGET)/$(KERNEL_FILE_NAME).unstripped: $(XNU_EXTERNAL_KERNEL_ARCHIVES)'
        need((root/'makedefs/MakeInc.kernel').read_text().count(rule)==1,'Bad relink rule')
        need((root/'config/MASTER.arm64.bcm2837').is_file() and
             (root/'pexpert/pexpert/arm64/BCM2837.h').is_file(),'Missing prior BCM2837 support')
    return dict(public_xnu_candidate=CONFIG['os']['xnu_version'],source_matches_shipped_version=False,
                independently_applicable=base,ordered_apply_only=group)


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    for name in ('unixnu','xnu','manifest','kernelcache','device-tree','hardware'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--report',type=Path)
    args=parser.parse_args()
    u=args.unixnu.resolve()
    need(git(u,'rev-parse','HEAD').decode().strip()==Q['unixnu_revision'],'Wrong upstream')
    sys.path.insert(0,str(u/'scripts'))
    m,k=args.manifest.read_bytes(),args.kernelcache.read_bytes()
    result=verify_cache(m,k)
    for bad_m,bad_k in ((m[:-1],k),(m,k[:-1])):
        try:
            verify_cache(bad_m,bad_k)
        except ValueError:
            continue
        raise RuntimeError('Truncated data passed')
    result.update(check_tree(m,args.device_tree.read_bytes(),args.hardware))
    result.update(check_patches(u,args.xnu.resolve()))
    result.update(truncation_tests=2,compiled=False,device_boot_tested=False)
    output=json.dumps(result,indent=2)+'\n'
    print(output)
    if args.report:
        args.report.write_bytes(output.encode())
