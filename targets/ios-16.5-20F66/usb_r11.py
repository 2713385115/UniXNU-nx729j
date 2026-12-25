"""NX729J #89 -> R11: omit the second firmware's USB data plane, not its power control."""
import hashlib, json, subprocess, sys
from pathlib import Path

REV='f8cd5789f33614fabee0901fbb512b050efbaa58'
BASE='Platforms/ZTE/nx729jPkg/Include/'
AP='FC510EE7-FFDC-11D4-BD41-0080C73C8881'
DROP=('UsbfnDwc3Dxe','XhciPciEmulationDxe','XhciDxe','UsbBusDxe','UsbKbDxe',
      'UsbMassStorageDxe','UsbMsdDxe','UsbDeviceDxe','UsbConfigDxe','UsbInitDxe')
INPUTS={
 'DXE.inc':('e4dd7e221dbdae320cd9af53279bba3b8c69c5b4d012bad87d494d0b15518415',
            '3e34a716f98c4164c31ad8e95733780e410b913fe049d95c4a47702de6d4ecf2',DROP),
 'APRIORI.inc':('83ff82ba9ba0958d7342a092e7f91fdd8a88cd014709d247b26f9c82cc91dc09',
                '9958e1027ee09a845db9d7b1ee48842a579ffaa00365920d19002e5078940724',DROP[:-1])}
# Derived from #89 minus only the named controller/bus consumers.
ORDER='b90c66db55106a08c4018d65de77f8843737ec61f46ce13d10004a0fbb175807'
MODULES='b411a357976cb91531405b4745a7ff8ebad745e461f5c0754bcb2040792ebc98'
def sha(b):return hashlib.sha256(b).hexdigest()
def need(ok,msg):
    if not ok:raise ValueError(msg)
def stage(fw,probe):
    pin=probe/'docs/pins.json'
    need(not pin.is_symlink() and pin.resolve().is_relative_to(probe.resolve()),'unsafe pins')
    obj=json.loads(pin.read_bytes())
    need(obj['uefi']==REV,'wrong firmware')
    hashes=obj['firmware_after_patch_lf']
    need(hashes.get(BASE+'DXE.inc')==INPUTS['DXE.inc'][0] and BASE+'APRIORI.inc' not in hashes,'prior stage')
    outputs={}
    for name,(before,after,remove) in INPUTS.items():
        file=fw/(BASE+name)
        need(not file.is_symlink() and file.resolve().is_relative_to(fw.resolve()),'unsafe include')
        src=file.read_bytes().replace(b'\r\n',b'\n')
        need(sha(src)==before,'source mismatch '+name)
        kept=[];removed=[]
        for line in src.splitlines(keepends=True):
            path=line.strip()
            if path.startswith(b'INF ') and path.endswith(b'.inf'):
                key=path.rsplit(b'/',1)[-1][:-4].decode('ascii')
                if key in remove:
                    removed.append(key)
                    continue
            kept.append(line)
        result=b''.join(kept)
        need(tuple(removed)==remove and sha(result)==after,'unexpected edit '+name)
        outputs[file]=result
        hashes[BASE+name]=after
    for file,data in outputs.items():file.write_bytes(data)
    pin.write_text(json.dumps(obj,indent=2)+'\n',encoding='utf8')
    print('R11: omitted 10 DXE entries and 9 APRIORI entries; USB power and physical buttons retained')
def verify(main):
    import check_embedded as ce
    rows=list(ce.files(main))
    ids=sorted(g+':'+str(k) for g,k,_ in rows if k in (7,8,9))
    need(len(ids)==88 and sha('\n'.join(ids).encode())==MODULES,'unexpected DXE/application set')
    ap=[(k,p) for g,k,p in rows if g==AP]
    need(len(ap)==1 and ap[0][0]==2,'missing or duplicate APRIORI')
    p=ap[0][1]
    need(len(p)==4+72*16 and ce.u24(p)==len(p) and p[3]==25 and sha(p[4:])==ORDER,'dispatch order')
    print('R11 FV: verified 88 driver/application identities and 72 dispatch entries')
if __name__=='__main__':
    fw=Path('uefi')
    if sys.argv[1:]==['stage']:
        need(subprocess.check_output(['git','-C',str(fw),'rev-parse','HEAD'],text=True).strip()==REV,'unexpected checkout')
        need(not Path('probe/docs/pins.json').samefile('device/docs/pins.json'),'disposable probe required')
        stage(fw,Path('probe'))
    elif sys.argv[1:]==['check']:
        verify((fw/'Build/nx729jPkg/DEBUG_CLANGPDB/FV/FVMAIN.Fv').read_bytes())
    else:raise SystemExit('stage or check')
