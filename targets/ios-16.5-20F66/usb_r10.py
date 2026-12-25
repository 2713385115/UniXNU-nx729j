"""NX729J #88 -> USB-R10. Select the stock USB config driver in a disposable build only."""
from pathlib import Path
import hashlib,json,sys,subprocess

BINREV='a1501e0c2e642d6ac0d8f52c85af2a67b75a7799'
CFG='Binaries/nx729j/QcomPkg/Drivers/UsbConfigDxe/UsbConfigDxe'
GUID='CD823A4D-7DEC-4531-AE5D-4134FA4127B8'
OLD='e26b554a66c64c69ffc186fb490191e0f1e423917bea94feddf6e6222268abed'
NEW='83c4220740ce43454bcfd0bb2046c5a9d9d84bebe76788ed6bb6f02499a60cd7'
def sha(b):return hashlib.sha256(b).hexdigest()
def oid(b):return hashlib.sha1(('blob %d'%len(b)).encode()+b'\0'+b).hexdigest()
def need(x,why):
    if not x: raise ValueError(why)
def stage(fw,probe):
    pins=probe/'docs/pins.json'
    data=json.loads(pins.read_bytes())
    need(data['uefi_gitlinks']['Binaries']==BINREV,'wrong source pin')
    files=data['uefi_files']
    refs=data['uefi_indirect']
    inf,alt,stock,dep=[CFG+x for x in ('.inf','.patched.efi','.efi','.depex')]
    for k in (inf,alt,stock,dep):
        f=fw/k
        need(f.is_file() and not f.is_symlink() and f.resolve().is_relative_to(fw.resolve()),'invalid input path')
    raw,a,b,d=[(fw/k).read_bytes() for k in (inf,alt,stock,dep)]
    need(oid(raw)==files[inf]=='f7a95827e63dd994a13acbbb18f3412472ad4eec','INF drift')
    need(oid(d)==refs[dep]=='89c248fc5d7cb89b13f791f4987981f52f1a2f05','dependency drift')
    need(oid(a)==refs[alt] and sha(a)==OLD,'alternate driver drift')
    need(sha(b)==NEW and oid(b)=='8b2c56b78ad1e03bc98b9f380b2011e37696114e','stock driver drift')
    need(len(a)==len(b)==86016 and a[:0x536c]==b[:0x536c] and a[0x5370:]==b[0x5370:],'not a single instruction delta')
    need(stock not in refs and raw.count(b'PE32|UsbConfigDxe.patched.efi|*')==1,'unexpected selection')
    chosen=raw.replace(b'PE32|UsbConfigDxe.patched.efi|*',b'PE32|UsbConfigDxe.efi|*')
    need(sha(chosen)=='17c0b55d19e36b29c11eac6cf45b285d7b85af5c48fad4d44715e4422348b8a4','bad selection')
    files[inf]=oid(chosen)
    refs[stock]=oid(b)  # retain both original checks as well
    (fw/inf).write_bytes(chosen)
    pins.write_text(json.dumps(data,indent=2)+'\n',encoding='utf8')
    print('R10: selected pinned unmodified UsbConfigDxe; no PE edits')
def check_pe(body):
    pos=0;images=[]
    while pos<len(body):
        n=int.from_bytes(body[pos:pos+3],'little')
        need(4<=n<=len(body)-pos,'bad section')
        if body[pos+3]==0x10:images.append(body[pos+4:pos+n])
        pos=(pos+n+3)&~3
    need(len(images)==1 and sha(images[0])==NEW,'wrong final USB config PE')
def verify(main):
    import check_embedded as fw
    rows=[(k,b) for g,k,b in fw.files(main) if g==GUID]
    need(len(rows)==1 and rows[0][0]==7,'missing/duplicate config')
    check_pe(rows[0][1])
    print('R10: final FVMAIN contains exactly one stock USB config driver',NEW)
if __name__=='__main__':
    mode=sys.argv[1]
    fw=Path('uefi')
    if mode=='stage':
        need(Path('probe/docs/pins.json').resolve()!=Path('device/docs/pins.json').resolve(),'disposable input required')
        need(subprocess.check_output(['git','-C',str(fw/'Binaries'),'rev-parse','HEAD'],text=True).strip()==BINREV,'binary revision')
        stage(fw,Path('probe'))
    elif mode=='check':
        verify((fw/'Build/nx729jPkg/DEBUG_CLANGPDB/FV/FVMAIN.Fv').read_bytes())
    else:raise SystemExit('stage or check')
