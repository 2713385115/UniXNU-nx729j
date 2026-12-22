"""NX729J SM8550 / XNU 8796.121.2 / early CDC TX, no command worker."""
import hashlib, json, os, subprocess, sys
from pathlib import Path
REV = 'e2e2b7c7c7499fa5ff504f6624f745eb54244d2a'

def change(text, anchor, new):
    if text.count(anchor) != 1:
        raise ValueError('USB profile source drift')
    return text.replace(anchor, new)

def stage(repo, dest):
    def git(*args):
        return subprocess.check_output(['git','-C',str(repo),*args])
    if git('rev-parse','HEAD').decode().strip() != REV:
        raise ValueError('wrong USB driver revision')
    dest.mkdir(parents=True,exist_ok=False)
    hashes = {}
    for f in git('ls-tree','-r','--name-only',REV,'--','include','kernel','soc','usb','scripts/build.py').decode().splitlines():
        content = git('show',REV+':'+f)
        if f=='soc/Sm8550.h':
            content=change(content.decode(),'#define QUD_PSCI_SMC_RESET 1','#define QUD_PSCI_SMC_RESET 0').encode()
        if f=='kernel/QcomXnuUsbDebug.c':
            anchor='int qcom_usb_debug_control_start(void)\n{'
            content=change(content.decode(),anchor,anchor+'\n    if (!QUD_PSCI_SMC_RESET) return 0; /* NX729J: log only */').encode()
        if f=='scripts/build.py':
            content=change(content.decode(),"defines = [","defines = ['-DQUD_SCREENSHOT_MAX_BYTES=1024u', ").encode()
        path=dest/f
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(content)
        hashes[f]=hashlib.sha256(content).hexdigest()
    digest=hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()
    if digest != '96a57024d8e444203e787001c4390f807ab3337770384db7ec4c60fd8dba52f8':
        raise ValueError('unexpected staged USB files')
    print('TX-only overlay',REV,digest)

def build():
    module=Path(os.environ['NX_USB_MODULE'])
    llvm=Path(os.environ['NX_USB_LLVM'])
    out=Path(os.environ['NX_USB_ARCHIVES'])
    reference=Path('build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/pexpert/DEVELOPMENT/pe_kprintf.o.json').resolve()
    subprocess.run([sys.executable,str(module/'scripts/build.py'),'--compile-record',str(reference),
                    '--ar',str(llvm/'llvm-ar'),'--nm',str(llvm/'llvm-nm'),'--output',str(out)],check=True)
    report=json.loads((out/'build-report.json').read_text())
    if not report['successful_archive'] or report['userlog_enabled'] or '_PE_halt_restart' in report['external_imports']:
        raise ValueError('unexpected USB archive')
    print('NX729J USB log archive SHA256',report['archive_sha256'])

if __name__=='__main__':
    if len(sys.argv)==4 and sys.argv[1]=='stage':
        stage(Path(sys.argv[2]),Path(sys.argv[3]))
    elif len(sys.argv)==1:
        build()
    else:
        raise SystemExit('usage: build-nx-usblog.py [stage SRC NEW_DIR]')
