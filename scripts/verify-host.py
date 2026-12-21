#!/usr/bin/env python3
"""Verify the host-only 21H461 board target against pinned UniXNU sources."""
import sys,struct,json,hashlib,subprocess,tempfile,shutil,argparse,tomllib
from pathlib import Path
D=Path(__file__).resolve().parents[1]
pins=json.loads((D/'docs/pins.json').read_text())
def require(ok,msg):
    if not ok: raise ValueError(msg)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def call(args,cwd=None):
    return subprocess.run([str(a) for a in args],cwd=cwd,check=True,capture_output=True,text=True,encoding='utf-8').stdout
def decode(blob):
    at=0; result={}
    def parse(parent,depth):
        nonlocal at
        require(depth<32 and at+8<=len(blob),'ADT bounds')
        n,k=struct.unpack_from('<II',blob,at); at+=8
        values={}
        for _ in range(n):
            tag,z=struct.unpack_from('<32sI',blob,at);at+=36
            key=tag.split(b'\0',1)[0].decode()
            require(key not in values and at+z<=len(blob),'malformed ADT '+key)
            values[key]=blob[at:at+z];at+=(z+3)&~3
        name=values['name'].rstrip(b'\0').decode()
        path=parent+'/'+name
        require(path not in result,'duplicate ADT node')
        result[path]=values
        for _ in range(k):parse(path,depth+1)
    parse('',0)
    require(at==len(blob),'extra ADT bytes')
    return {k.removeprefix('/device-tree'):v for k,v in result.items()}
def validate(adt):
    t=decode(adt)
    for k in ['/chosen','/cpus','/arm-io/intc','/psci','/defaults','/options','/product']: require(k in t,k)
    require(b'nubia,nx729j' in t['']['compatible'].split(b'\0'),'hardware identity')
    ch=t['/chosen']
    require(struct.unpack('<QQ',ch['dram-base']+ch['dram-size'])==(0x80000000,0x80000000),'low DDR window')
    require(len(ch['random-seed'])==256 and struct.unpack('<I',ch['chip-id'])[0]==0x207,'fixture fields')
    # The OS's root identity and the actual board compatibility are independent.
    require(t['']['model'].rstrip(b'\0')==b'iPad7,1','wrong OS identity')
    cpus=[v for k,v in t.items() if k.startswith('/cpus/')]
    require(len(cpus)==8,'CPU count')
    for i,c in enumerate(cpus):
        for k,v in [('reg',i*256),('timebase-frequency',19200000),('cluster-type',ord('E' if i<3 else 'P'))]:
            require(struct.unpack('<I',c[k])[0]==v,'CPU '+str(i)+' '+k)
    base=struct.unpack('<QQQ',t['/arm-io']['ranges'])[1]
    x,xs,y,ys=struct.unpack('<QQQQ',t['/arm-io/intc']['reg'])
    require((base+x,xs,base+y,ys)==(0x17100000,0x10000,0x17180000,0x200000),'GICv3 register translation')
    require(t['/psci']['method'].rstrip(b'\0')==b'smc','PSCI')
    require([k for k in t if k.startswith('/arm-io/')]==['/arm-io/intc'],'unexpected I/O activation')
def check_patch_order(paths, expected):
    """Pin LF Git contents, not core.autocrlf's working-tree representation."""
    require(len(paths)==len(expected), f'patch count: {len(paths)} vs {len(expected)}')
    for i,(path,ref) in enumerate(zip(paths,expected,strict=True),1):
        p=Path(path)
        require(p.name==ref['file'],f"patch #{i}: expected {ref['file']}, got {p.name}")
        data=p.read_bytes().replace(b'\r\n',b'\n')
        digest=hashlib.sha256(data).hexdigest()
        require(digest==ref['sha256'],f"patch #{i} {p.name}: expected {ref['sha256']}, got {digest}")
    return expected

def run(a):
    u=a.unixnu.resolve();f=a.uefi.resolve()
    require(call(['git','rev-parse','HEAD'],u).strip()==pins['unixnu'],'UniXNU version')
    require(call(['git','rev-parse','HEAD'],f).strip()==pins['uefi'],'firmware version')
    sys.path.insert(0,str(u/'scripts'))
    from unixnu import cli,feeds,kernel,devicetree,config
    raw=call([sys.executable,u/'unixnu','status','--json','-D',D],u)
    status=json.loads(raw)
    require(status['configured'] and status['configuration']=='nx729j_defconfig','select nx729j_defconfig first')
    board=status['board']
    require(status['schema_version']==2 and board['ipsw']['build']=='21H461','OS/profile')
    require(board['arch']['page_size']==4096 and board['os']['xnu_revision']==pins['references']['xnu'],'kernel revision')
    mods={m['name']:m['revision'] for m in status['modules'] if m['kind'] in ('soc','driver','kit')}
    require(mods==pins['modules'],'actual module commits do not match pinned Git trees')
    refs={m['name']:m['pin']for m in status['modules']if m['kind']=='refer'}
    require(refs==pins['references'],'reference pin drift')
    series=check_patch_order(status['patch_order'],pins['xnu_patches'])
    cfg=config.parse_config(Path(status['config_path']).read_text())
    for k in ('ARM_DT_PLATFORM','ARMCPU','NATIVE_ARCH_TIMER','NATIVE_CS_HASH_CACHE'):
        require(cfg.get('XNU_'+k) is True,'expected enabled '+k)
    for k in ('NATIVE_ADRENO','NATIVE_UFS','ARM64_16K_PAGES','NATIVE_LEGACY_DISPLAY','OWNER_DATA_MOUNT'):
        require(cfg.get('XNU_'+k) is False,'unexpected active '+k)
    require(board['payload']['kernel_args']==['-v','serial=3','cpus=1'],'unexpected boot args')
    ctx=cli.Context(cli.parser().parse_args(['status','-D',str(D)]))
    feeds.resolve(ctx)
    require((ctx.tree/'kits/nx729j').is_dir(),'assemble tree first')
    kernel.preflight(ctx)
    dtb=devicetree.compile_hardware(ctx)
    hw=devicetree.read_fdt(dtb.read_bytes())
    require(hw.cells('qcom,board-id')==[0x10008,0],'board id')
    fdt=f/'Resources/DTBs/nx729j.dtb'
    require(sha(fdt)==pins['firmware_dtb_sha256'],'firmware DTB drift')
    stock=devicetree.read_fdt(fdt.read_bytes())
    def spans(tree):
        r=next(n for n in tree.children if n.name=='reserved-memory')
        return sorted((v[1],v[3]) for n in r.children if len(v:=n.cells('reg'))==4 and v[3] and v[0]==v[2]==0)
    rr=spans(hw)
    for name,commit in pins['uefi_gitlinks'].items():
        entry=call(['git','ls-tree','HEAD',name],f).split()
        require(entry[:3]==['160000','commit',commit], 'bad gitlink '+name)
    import re
    refs=set()
    for file in (f/'Platforms/ZTE/nx729jPkg').rglob('*'):
        if file.suffix in ('.inc','.fdf','.dsc'):
            refs.update(re.findall(r'Binaries/nx729j/[\w./-]+',file.read_text()))
    require(len(refs)==101 and refs=={p for p in pins['uefi_files'] if p.startswith('Binaries/')},'binary path drift')
    require(len(rr)==44 and rr==sorted(spans(stock)+[(0xa7100000,0x300000),(0xa760d000,0x40000)]),'reservation drift')
    for i,(start,size) in enumerate(rr):
        require(0x80000000<=start<start+size<=0x100000000,'bounds')
        if i:require(sum(rr[i-1])<=start,'memory overlap')
    # 1 is a test value, never packaged; generated identity/entropy are not exported.
    adt=devicetree.generate(dtb,board,unique_chip_id='1')
    validate(adt)
    patch=D/'patches/uefi/0001-nx729j-unixnu.patch'
    require(sha(patch)==pins['firmware_patch_sha256'],'patch changed')
    with tempfile.TemporaryDirectory() as td:
        tmp=Path(td)
        # Apply to a disposable copy, not the checkout.
        for name in pins['firmware_after_patch_lf']:
            (tmp/name).parent.mkdir(parents=True,exist_ok=True)
            (tmp/name).write_bytes((f/name).read_text().encode())
        for name in ['Silicon/Silicium/SiliciumPkg/SiliciumPkg.dsc.inc','Resources/DTBs/nx729j.dtb','Resources/Configs/nx729j.toml']:
            (tmp/name).parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(f/name,tmp/name)
        if not all(sha(tmp/name)==h for name,h in pins['firmware_after_patch_lf'].items()):
            # git apply --no-index also works outside a checkout.
            call(['git','apply','--no-index','--check',patch],tmp)
            call(['git','apply','--no-index',patch],tmp)
        import runpy
        mod=runpy.run_path(str(D/'scripts/check-nx729j-firmware.py'))
        mod['verify_layout'](D,tmp,ctx.tree,pins)
        if a.inputs:mod['verify_inputs'](a.inputs.resolve(),pins)
        c=(tmp/'Platforms/ZTE/nx729jPkg/Library/MemoryMapLib/MemoryMapLib.c').read_text()
        ram_rows=mod['check_ram'](c,spans(stock))
        try:
            mod['check_ram'](c.replace(
                next(line for line in c.splitlines() if '"NX ramoops"' in line),''),spans(stock))
        except SystemExit as e:
            require('unprotected FDT range at 0xc0000000' in str(e),'unexpected negative control')
        else:raise ValueError('ramoops omission went undetected')
    report=dict(scope='host-only',uefi_low_ram_descriptors=ram_rows,firmware_paths=len(pins['uefi_files'] | pins['uefi_indirect']),
                firmware_blobs_checked=bool(a.inputs),uefi_built=False,ramoops_negative_test='pass',profile=board['board']['os_profile'],dtb_bytes=dtb.stat().st_size,
                dtb_sha256=sha(dtb),test_adt_bytes=len(adt),selected_components=len(status['components']),
                patch_count=len(series),cpu_count=8,reservations=len(rr),storage_enabled=False,
                firmware_patch='validated on disposable copy',kernel_built=False,device_boot_tested=False)
    print(json.dumps(report,indent=2))
    if a.report:a.report.write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--unixnu',type=Path,required=True)
    p.add_argument('--uefi',type=Path,required=True)
    p.add_argument('--inputs',type=Path,help='root with Binaries and Silicium-ACPI submodules')
    p.add_argument('--report',type=Path)
    try:run(p.parse_args())
    except subprocess.CalledProcessError as e:sys.exit(e.stderr or str(e))
