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
        if f=='include/QcomXnuUsbDebug.h':
            content=change(content.decode(),'control_rejected;',
                'control_rejected;\n    uint32_t nx_stage, nx_seen, nx_wait;').encode()
        if f=='kernel/QcomXnuUsbDebug.c':
            # Snapshot only: the reset diagnostic remains disabled.
            s=change(content.decode(),'static void diag_checkpoint(unsigned int checkpoint)\n{',
                'static void diag_checkpoint(unsigned int checkpoint)\n{\n    native.status.nx_stage = checkpoint;')
            a='    native.status.traces++;'
            s=change(s,a,a+'''
    /* History, not current line state. SET_CONFIGURATION is a request only. */
    if (event == DWC3_TRACE_SETUP) {
        native.status.nx_seen |= 1u;
        if ((a >> 16) == 0x8006u) native.status.nx_seen |= 2u;
        if (a == 0x00090001u) native.status.nx_seen |= 4u;
    } else if (event == DWC3_TRACE_READY) {
        if (a) native.status.nx_seen |= 8u;
        if (a && b) native.status.nx_seen |= 16u;
    }''')
            a='    diag_checkpoint(QCOM_USB_DEBUG_DIAG_ENUM_DONE);'
            content=change(s,a,'    native.status.nx_wait = dwc3_ready(native.core) ? 1u : 2u;\n'+a).encode()
        if f=='scripts/build.py':
            content=change(content.decode(),"defines = [","defines = ['-DQUD_SCREENSHOT_MAX_BYTES=1024u', ").encode()
        path=dest/f
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(content)
        hashes[f]=hashlib.sha256(content).hexdigest()
    digest=hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()
    if digest != '1963ba799360fa8c35f926ce27a6f485d92ad6ba1b77446110558c095fa89855':
        raise ValueError('unexpected staged USB files')
    path = dest / 'include/QcomXnuUsbDebug.h'
    patched = change(path.read_text(), '    uint64_t dma_pa, counter_frequency, cache_line, dropped;\n    uint32_t domain_result, domain_stage, domain_bank, domain_slot, domain_asid;\n', '    uint64_t dma_pa, counter_frequency, cache_line, dropped;\n    uint32_t observed_slot_plus1, observed_smr, observed_s2cr;\n    unsigned int nx_matches, nx_refs, nx_scanned, nx_total, nx_banks;\n    uint32_t domain_result, domain_stage, domain_bank, domain_slot, domain_asid;\n').encode()
    path.write_bytes(patched)
    hashes['include/QcomXnuUsbDebug.h'] = hashlib.sha256(patched).hexdigest()
    path = dest / 'kernel/QcomXnuUsbDebug.c'
    patched = change(path.read_text(), '    native.status.domain_slot = native.lease.index;\n    native.status.domain_asid = native.lease.asid;\n', '    native.status.domain_slot = native.lease.index;\n    native.status.nx_matches = native.lease.nx_matches;\n    native.status.nx_refs = native.lease.nx_refs;\n    native.status.nx_scanned = native.lease.nx_scanned;\n    native.status.nx_total = native.lease.stream_count;\n    native.status.nx_banks = native.lease.bank_count;\n    native.status.observed_slot_plus1 = native.lease.observed_slot_plus1;\n    native.status.observed_smr = native.lease.observed_smr;\n    native.status.observed_s2cr = native.lease.observed_s2cr;\n    native.status.domain_asid = native.lease.asid;\n').encode()
    path.write_bytes(patched)
    hashes['kernel/QcomXnuUsbDebug.c'] = hashlib.sha256(patched).hexdigest()
    path = dest / 'soc/QcomUsbDmaDomain.c'
    patched = change(path.read_text(), '  QUSB_U32 i,smr,s2cr,mask,id,matches=0,first=0xffffffffU,oldsmr=0,olds2cr=0;\n  for(i=0;i<l->stream_count;i++) {\n    if(!p->read32(p->cookie,QUSB_SMMU_BASE+0x800+4*i,&smr)||\n       !p->read32(p->cookie,QUSB_SMMU_BASE+0xc00+4*i,&s2cr))return QusbDomainReadFailed;\n    if(l->extended_stream_ids?!(s2cr&(1U<<10)):!(smr&0x80000000U)) {\n      if(first==0xffffffffU) {first=i;oldsmr=smr;olds2cr=s2cr;} continue;\n    }\n    if(used&&(s2cr&255U)<l->bank_count) used[s2cr&255U]=1;\n    mask=(smr>>16)&(l->extended_stream_ids?0xffffU:0x7fffU);\n    id=smr&(l->extended_stream_ids?0xffffU:0x7fffU);\n    if((QUSB_STREAM_ID&~mask)!=(id&~mask))continue;\n    matches++;\n    if(!installed||i!=l->index||smr!=l->new_smr||s2cr!=l->new_s2cr)return QusbDomainStreamExists;\n  }\n  if(installed)return matches==1?QusbDomainOkay:QusbDomainOwnershipChanged;\n  if(matches)return QusbDomainStreamExists;\n  if(first==0xffffffffU)return QusbDomainNoSlot;\n', '  QUSB_U32 i,smr,s2cr,mask,id,matches=0,first=0xffffffffU,oldsmr=0,olds2cr=0;\n  unsigned char refs[128]={0};\n  for(i=0;i<l->stream_count;i++) {\n    if(!p->read32(p->cookie,QUSB_SMMU_BASE+0x800+4*i,&smr)||\n       !p->read32(p->cookie,QUSB_SMMU_BASE+0xc00+4*i,&s2cr))return QusbDomainReadFailed;\n    if (!installed) l->nx_scanned=i+1U;\n    if(l->extended_stream_ids?!(s2cr&(1U<<10)):!(smr&0x80000000U)) {\n      if(first==0xffffffffU) {first=i;oldsmr=smr;olds2cr=s2cr;} continue;\n    }\n    if (!installed && ((s2cr>>16)&3U)==0U && (s2cr&255U)<l->bank_count)\n      refs[s2cr&255U]++;\n    if(used&&(s2cr&255U)<l->bank_count) used[s2cr&255U]=1;\n    mask=(smr>>16)&(l->extended_stream_ids?0xffffU:0x7fffU);\n    id=smr&(l->extended_stream_ids?0xffffU:0x7fffU);\n    if((QUSB_STREAM_ID&~mask)!=(id&~mask))continue;\n    if (!installed && !matches) {\n      l->observed_slot_plus1=i+1U; l->observed_smr=smr; l->observed_s2cr=s2cr;\n    }\n    matches++;\n    if (!installed) { l->nx_matches=matches; continue; }\n    if(i!=l->index||smr!=l->new_smr||s2cr!=l->new_s2cr)return QusbDomainStreamExists;\n  }\n  if(installed)return matches==1?QusbDomainOkay:QusbDomainOwnershipChanged;\n  if(matches) {\n    if (((l->observed_s2cr>>16)&3U)==0U && (l->observed_s2cr&255U)<l->bank_count)\n      l->nx_refs=refs[l->observed_s2cr&255U];\n    return QusbDomainStreamExists;\n  }\n  if(first==0xffffffffU)return QusbDomainNoSlot;\n').encode()
    path.write_bytes(patched)
    hashes['soc/QcomUsbDmaDomain.c'] = hashlib.sha256(patched).hexdigest()
    path = dest / 'soc/QcomUsbDmaDomain.h'
    patched = change(path.read_text(), '  QUSB_U32 magic, active, phase, operation;\n  QUSB_U32 index, cb, asid, extended_stream_ids, stream_count, bank_count;\n', '  QUSB_U32 magic, active, phase, operation;\n  QUSB_U32 observed_slot_plus1, observed_smr, observed_s2cr;\n    unsigned int nx_matches, nx_refs, nx_scanned, nx_total, nx_banks;\n  QUSB_U32 index, cb, asid, extended_stream_ids, stream_count, bank_count;\n').encode()
    path.write_bytes(patched)
    hashes['soc/QcomUsbDmaDomain.h'] = hashlib.sha256(patched).hexdigest()
    digest=hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()
    if digest != '4326db3455b447899d011412dbb4e8a5ff1e51671ff14ab5b44353ab01ed5e36': raise ValueError('USB-R2 overlay mismatch')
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
