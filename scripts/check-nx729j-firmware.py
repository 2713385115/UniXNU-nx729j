#!/usr/bin/env python3
"""Check NX729J Mu integration before EDK II. Never applies a patch."""
from pathlib import Path
import argparse,hashlib,json,os,subprocess,tomllib,re
def check(ok,why):
    if not ok: raise SystemExit('FAIL: '+why)
def verify_inputs(f,pins):
    def git(root,*args):
        return subprocess.check_output(['git','-C',str(root),*args],text=True).strip()
    for name,commit in pins['uefi_gitlinks'].items():
        check(git(f/name,'rev-parse','HEAD')==commit,'wrong gitlink: '+name)
    for name,oid in (pins['uefi_files'] | pins['uefi_indirect']).items():
        path=f/name
        check(path.is_file(), 'missing firmware input: '+name)
        data=path.read_bytes()
        actual=hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
        check(actual==oid,'Git blob mismatch; use a clean LF checkout: '+name)

def check_ram(c,spans):
    rows=[]
    for line in c.splitlines():
        if not line.strip().startswith('{"'):continue
        name,x,z,hob,kind,attr,mem,cache=[v.strip(' "') for v in line.strip().strip(',{}').split(',')]
        base=int(x,0)
        if base>=0x80000000:
            size=int(z,0)
            check(size>0 and not (base|size)&4095, 'unaligned '+name)
            rows.append((base,base+size,name,hob,mem))
    rows.sort()
    for left,right in zip(rows,rows[1:]):
        check(left[1]<=right[0],left[2]+' overlaps '+right[2])
    check([(a,b) for a,b,n,_,m in rows if n=='DXE Heap' and m=='Conv']==[(0xc0200000,0xc7cc0000)],'DXE arena')
    for base,size in spans:
        pos=base
        for a,b,name,hob,mem in rows:
            if a<=pos<b and mem=='Reserv' and hob in ('AddMem','HobOnlyNoCacheSetting'):
                pos=b
                if pos>=base+size:break
        check(pos>=base+size,'unprotected FDT range at '+hex(pos))
    return len(rows)

def verify(d,f,tree=None):
    pins=json.loads((d/'docs/pins.json').read_text())
    rev=subprocess.check_output(['git','-C',str(f),'rev-parse','HEAD'],text=True).strip()
    check(rev==pins['uefi'],'unexpected UEFI commit '+rev)
    verify_inputs(f,pins)
    verify_layout(d,f,tree,pins)
def verify_layout(d,f,tree,pins):
    def sha(b): return hashlib.sha256(b).hexdigest()
    def text(p): return (f/p).read_text(encoding='utf-8')
    for p,expected in pins['firmware_after_patch_lf'].items():
        check(sha(text(p).encode())==expected,'missing NX729J integration or drift in '+p)
    check(sha((f/'Resources/DTBs/nx729j.dtb').read_bytes())==pins['firmware_dtb_sha256'],'wrong boot DTB')
    cfg=tomllib.loads(text('Resources/Configs/nx729j.toml'))
    check(cfg['uefi_fd']==dict(base=0xa7100000,size=0x300000),'unexpected FD span')
    check(cfg['boot_image']['header_version']==4 and cfg['boot_image_kernel']['append_dtb'],'boot image mismatch')
    platform='Platforms/ZTE/nx729jPkg/'
    dsc=text(platform+'nx729j.dsc')
    check(all('PcdFrameBuffer'+k+'|'+str(v) in dsc for k,v in [('Width',1116),('Height',2480),('ColorDepth',32)]),'GOP dimensions')
    fdf=text(platform+'nx729j.fdf')
    check('!include Include/DXE.inc' in fdf,'missing DXE include')
    dx=text(platform+'Include/DXE.inc')
    common=text('Silicon/Silicium/SiliciumPkg/SiliciumPkg.dsc.inc')
    for key in ('DxeHobLib/DxeHobLib.inf','BaseFdtLib/BaseFdtLib.inf','DiskIoDxe/DiskIoDxe.inf','EnhancedFatDxe/Fat.inf'):
        check(key in common,'common library / component missing: '+key)
    for key in ('DiskIoDxe/DiskIoDxe.inf','EnhancedFatDxe/Fat.inf','EnglishDxe/EnglishDxe.inf'):
        check(key in dx,'FDF missing '+key)
    for inf in ['UniXNUPkg/Application/UniXNU/UniXNU.inf','UniXNUPkg/Driver/UniXNUDxe/UniXNUDxe.inf',
                'UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.inf','DarwinBootPkg/Driver/DarwinBoot.inf']:
        check(dsc.count(inf)==1 and (fdf+dx).count('INF '+inf)==1,'DSC/FV count: '+inf)
        if tree is not None:
            spec=tree/('drivers/DarwinBoot' if inf.startswith('Darwin') else 'package')/inf
            check(spec.is_file(),'source missing: '+str(spec))
    print('PASS: NX729J pinned firmware source, FD/GOP, DSC, FDF and 4 module paths; no FD build implied')
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--device',type=Path,default=os.getenv('UNIXNU_DEVICE') or Path(__file__).resolve().parents[1])
    ap.add_argument('--uefi',type=Path,default=os.getenv('UNIXNU_UEFI'))
    ap.add_argument('--tree',type=Path,default=Path.cwd() if os.getenv('UNIXNU_DEVICE') else None)
    a=ap.parse_args()
    if not a.uefi: ap.error('supply --uefi')
    verify(a.device,a.uefi,a.tree)
