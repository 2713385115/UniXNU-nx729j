"""NX729J 20F66 only: stage a separate DarwinBoot module. Never edit the shared checkout."""
import ast, difflib, hashlib, re, shutil, struct, sys, tomllib, uuid
from pathlib import Path

DB='28bf7aead2e1aa5db8433c58db5d3c9bad8bc71d'
MAP='Platforms/ZTE/nx729jPkg/Library/MemoryMapLib/MemoryMapLib.c'
DR='DarwinBootPkg/Driver'
PINS={'BootArgs.h':'1d6b172a306bf5d3fc409d22bd7e674d166e5fde92652c4135de5c79f3eddd16',
      'DarwinBoot.c':'c69b5d21d7e0d837b1a74bd9c22ac71d473d4edf66b2e2cdb28a7784dc5a8ceb'}
MARK='NX729J R4 8796: cmd=608'
def need(ok,msg):
    if not ok: raise ValueError(msg)
def sha(b):return hashlib.sha256(b).hexdigest()
def read(f,pin):
    b=f.read_bytes().replace(b'\r\n',b'\n')
    need(sha(b)==pin,'source drift: '+f.name)
    return b.decode()
def once(s,a,b):
    need(s.count(a)==1,'anchor drift '+a[:46])
    return s.replace(a,b)
def command(s):
    need(isinstance(s,str) and s.isascii() and '\0' not in s and len(s)<608,'8796 command: max 607 ASCII bytes, no NUL')
    return s
def literal(s,name):
    node,=[n.value for n in ast.parse(s).body if isinstance(n,ast.Assign) and
           any(isinstance(t,ast.Name) and t.id==name for t in n.targets)]
    return ast.literal_eval(node)
def preflight(target):
    stage=read(target/'stage3.py','ba3da64a47c4ddfee5a6b1a6e331ae566c49f55099da89d78603dc50704e13f4')
    fat=read(target/'fat_probe.py','f07adab39d19f14c73acc5de4678b05108643c99dd78c3458bcefec5ecc0735a')
    e,=[x for x in tomllib.loads(literal(stage,'CONFIG').decode())['entry'] if x['type']=='xnu']
    line=command(e['args'])
    need(line==' '.join(literal(fat,'ARGS'))=='-v serial=0 cpus=1 qcom-usb-debug=1 native-ufs-root=1 pmgr=2 native-source-storage=1','20F66 menu')
    return line
def reserved(fw):
    src=read(fw/MAP,'351bfab3a2b3a4b17d2ab405c5de68638be662b2ce19fc83f5e02116a3ce3761')
    rows=[l.split('}',1)[0][2:].split(',') for l in map(str.strip,src.splitlines()) if l.startswith('{"')]
    need(len(rows)==49,'map rows')
    r={}
    for row in rows:
        name,a,n,_,_,_,kind,_=map(str.strip,row)
        if kind=='Reserv':
            lo=int(a,0);hi=lo+int(n,0)
            need(lo<hi<2**64 and name.rstrip('"') not in r,'bad reserved range')
            r[name.rstrip('"')]=(lo,hi)
    need(r['Kernel']==(0xa8000000,0xb8000000) and r['NX ramoops']==(0xc0000000,0xc0200000),'board map')
    return r

GUARD=r'''// NX729J 20F66: no hole accounting or adoption of memory outside the owned run.
STATIC
BOOLEAN
Nx8796Profile (UINT64 Size, UINT64 Floor, UINTN Excluded, UINTN Outside, UINTN Inputs)
{
  return (Size == WINDOW_SIZE) && (Floor == 0) && (Excluded == MAX_UINTN) &&
         (Outside == MAX_UINTN) && (Inputs == MAX_UINTN);
}

STATIC
BOOLEAN
Nx8796Window (UINT64 Base, UINT64 Size)
{
  UINT64 End;

  if ((Size != WINDOW_SIZE) || (Base < 0x80000000ULL) ||
      ((Base & EFI_PAGE_MASK) != 0) || (Base > MAX_UINT64 - Size)) { return FALSE; }
  End = Base + Size;
  // Half-open ranges from the pinned NX729J MemoryMapLib, in addition to EFI ownership.
@RANGES@
  return TRUE;
}

// Accept unordered, adjacent descriptors. Reject holes, aliases and runtime pages.
// No boot service calls: the key of the final GetMemoryMap must remain valid.
STATIC
BOOLEAN
Nx8796Owned (CONST EFI_MEMORY_DESCRIPTOR *Map, UINTN Bytes, UINTN Stride, UINT64 Base, UINT64 Size)
{
  CONST EFI_MEMORY_DESCRIPTOR *D;
  UINT64 Cursor;
  UINT64 Next;
  UINT64 End;
  UINT64 Limit;
  UINTN  Off;

  if (!Nx8796Window (Base, Size) || (Map == NULL) || (Stride < sizeof (*Map)) ||
      ((Stride & 7) != 0) || (Bytes == 0) || ((Bytes % Stride) != 0)) { return FALSE; }
  Limit = Base + Size;
  Cursor = Base;
  while (Cursor < Limit) {
    Next = Cursor;
    for (Off = 0; Off < Bytes; Off += Stride) {
      D = (CONST EFI_MEMORY_DESCRIPTOR *)((CONST UINT8 *)Map + Off);
      if (D->PhysicalStart >= Limit) { continue; }
      if (((D->PhysicalStart & EFI_PAGE_MASK) != 0) || (D->NumberOfPages == 0) ||
          (D->NumberOfPages > (MAX_UINT64 - D->PhysicalStart) / EFI_PAGE_SIZE)) { return FALSE; }
      End = D->PhysicalStart + EFI_PAGES_TO_SIZE (D->NumberOfPages);
      if (End <= Cursor) { continue; }
      if ((D->Type != EfiLoaderCode) || ((D->Attribute & EFI_MEMORY_RUNTIME) != 0)) { return FALSE; }
      if (D->PhysicalStart <= Cursor) {
        if (Next != Cursor) { return FALSE; }
        Next = MIN (End, Limit);
      }
    }
    if (Next == Cursor) { return FALSE; }
    // No other descriptor may begin inside the span just covered.
    for (Off = 0; Off < Bytes; Off += Stride) {
      D = (CONST EFI_MEMORY_DESCRIPTOR *)((CONST UINT8 *)Map + Off);
      if ((D->PhysicalStart > Cursor) && (D->PhysicalStart < Next)) { return FALSE; }
    }
    Cursor = Next;
  }
  return TRUE;
}

'''
def edits(driver,r):
    old={k:read(driver/k,h) for k,h in PINS.items()}
    h=once(old['BootArgs.h'],'Darwin 23','NX729J XNU 8796.121.2')
    h=once(h,'CommandLine[1024]','CommandLine[608]')
    h=once(h,'STATIC_ASSERT (OFFSET_OF (DARWIN_BOOT_ARGS, MemorySizeActual) == 0x478, "memory ABI");','''STATIC_ASSERT (OFFSET_OF (DARWIN_BOOT_ARGS, DeviceTreeLength) == 0x68, "DT length ABI");
STATIC_ASSERT (OFFSET_OF (DARWIN_BOOT_ARGS, FlagsPadding) == 0x2cc, "padding ABI");
STATIC_ASSERT (OFFSET_OF (DARWIN_BOOT_ARGS, BootFlags) == 0x2d0, "flags ABI");
STATIC_ASSERT (OFFSET_OF (DARWIN_BOOT_ARGS, MemorySizeActual) == 0x2d8, "memory ABI");''')
    h=once(h,'== 0x480','== 0x2e0')
    c=once(old['DarwinBoot.c'],'CommandLine[1024]','CommandLine[sizeof (((DARWIN_BOOT_ARGS *)0)->CommandLine)]')
    c=once(c,'CopyMem (Args->CommandLine, CommandLine, sizeof (CommandLine));',
           'CopyMem (Args->CommandLine, CommandLine, sizeof (Args->CommandLine));')
    ranges='\n'.join(f'  if ((Base < 0x{hi:X}ULL) && (End > 0x{lo:X}ULL)) {{ return FALSE; }} // {k}' for k,(lo,hi) in r.items())
    anchor='STATIC\nEFI_STATUS\nAllocateWindow ('
    c=once(c,anchor,GUARD.replace('@RANGES@',ranges)+anchor)
    a='    Status = gBS->AllocatePages (AllocateAddress, EfiLoaderCode, EFI_SIZE_TO_PAGES (WindowSize), &Candidate);'
    c=once(c,a,'    if (!Nx8796Window (Candidate, WindowSize)) { continue; }\n'+a)
    a='  if (WindowSize == 0) { WindowSize = WINDOW_SIZE; }'
    c=once(c,a,a+'''
  if (!Nx8796Profile (WindowSize, WindowFloor, ExcludedOffset, OutsideOffset, InputsOffset)) {
    Status = EFI_UNSUPPORTED;
    goto Fail;
  }''')
    a='  PlaceImage (Address, &Kernel, TreeSize, RamdiskBytes, TrustCacheSize, AddonSize, PolicySize, &Layout);'
    c=once(c,a,'''  if (!Nx8796Window (Address, WindowSize) || (Allocated != WindowSize) ||
      (((Address ^ Kernel.Base) & (BLOCK_SIZE - 1)) != 0)) { Status = EFI_LOAD_ERROR; goto Fail; }
'''+a)
    a='  ZeroMem ((VOID *)(UINTN)Address, (UINTN)Used);'
    c=once(c,a,'''  if ((ArgsAddress < Address) || (ArgsAddress - Address < Kernel.End - Kernel.Base) ||
      (Used < SIZE_16KB) || (ArgsAddress - Address > Used - SIZE_16KB) ||
      (TreeAddress != ArgsAddress + SIZE_16KB) || (TreeSize > Address + Used - TreeAddress)) {
    Status = EFI_BAD_BUFFER_SIZE;
    goto Fail;
  }
'''+a)
    a='  Print (L"DARWINBOOT: ARM64 va='
    c=once(c,a,'  Print (L"'+MARK+r' size=0x%lx actual=0x%lx\n", Args->MemorySize, Args->MemorySizeActual);'+'\n'+a)
    a='    Status = gBS->ExitBootServices (mImage, Key);'
    c=once(c,a,'''    if ((Args->MemorySize != WindowSize) || (Args->MemorySizeActual != WindowSize) ||
        (Args->BootFlags != 0) || (Args->FlagsPadding != 0) ||
        (CompareMem (Args->CommandLine, CommandLine, sizeof (CommandLine)) != 0) ||
        !Nx8796Owned (Map, MapSize, Stride, Address, WindowSize)) {
      if (Attempt == 0) { Status = EFI_COMPROMISED_DATA; goto Fail; }
      CpuDeadLoop ();
      return EFI_ABORTED;
    }
'''+a)
    return old,{'BootArgs.h':h,'DarwinBoot.c':c}
def stage(u,fw,target,out):
    preflight(target)
    origin=u/'drivers/DarwinBoot'
    old,new=edits(origin/DR,reserved(fw))
    patch=''
    for name in old:
        path=DR+'/'+name
        patch+=''.join(difflib.unified_diff(old[name].splitlines(True),new[name].splitlines(True),'a/'+path,'b/'+path))
    need(not out.exists() and not out.is_symlink() and not out.resolve().is_relative_to(origin.resolve()),'use a fresh separate output')
    pkg=origin/'DarwinBootPkg'
    need(not pkg.is_symlink() and not any(f.is_symlink() for f in pkg.rglob('*')),'unexpected module link')
    out.mkdir()
    shutil.copytree(pkg,out/'DarwinBootPkg')
    for name,s in new.items():(out/DR/name).write_bytes(s.encode())
    import runpy
    runpy.run_path(str(target/"stage_iort.py"))["stage_iort"](out/DR,target/"darwin-iort.patch")
    return patch.encode()
def compare_module(u,fw,target,out):
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        ref=Path(t)/'DarwinBoot'
        patch=stage(u,fw,target,ref)
        need(patch==(target/'nx729j-538-r4.patch').read_bytes(),'wrong loader delta')
        def tree(root):
            files=list(root.rglob('*'))
            need(not any(p.is_symlink() for p in files),'unexpected source links')
            return {p.relative_to(root):sha(p.read_bytes()) for p in files if p.is_file()}
        need(tree(ref)==tree(out),'unreviewed DarwinBoot changes')
    return out/DR

def verify_fv(b):
    import check_fv
    guid,kind=check_fv.MODULES['DarwinBoot']
    need(check_fv.volume(b)[0].count((guid,kind))==1,'driver identity')
    ptr=(struct.unpack_from('<H',b,48)[0]+7)&~7
    while ptr+24<=len(b) and b[ptr:ptr+24]!=b'\xff'*24:
        size=int.from_bytes(b[ptr+20:ptr+23],'little')
        if b[ptr:ptr+16]==uuid.UUID(guid).bytes_le:
            need(MARK.encode('utf-16le') in b[ptr+24:ptr+size],'missing 8796 driver marker')
            return
        ptr=(ptr+size+7)&~7
    raise ValueError('DarwinBoot not found')
if __name__=='__main__':
    import subprocess
    here=Path(__file__).resolve().parent
    mode,u,fw,out=sys.argv[1:]
    u,fw,out=map(lambda x:Path(x).resolve(),(u,fw,out))
    db=u/'drivers/DarwinBoot'
    def git(*args):return subprocess.check_output(['git','-C',db,*args]).strip()
    need(git('rev-parse','HEAD').decode()==DB and not git('status','--porcelain','--untracked-files=all','--','DarwinBootPkg'),'clean pinned DarwinBoot required')
    if mode=='stage':
        patch=stage(u,fw,here,out)
        need(patch==(here/'nx729j-538-r4.patch').read_bytes(),'reviewed patch differs')
        print('R4 driver staged:',sha(patch))
    elif mode=='verify':
        import check_fv
        compare_module(u,fw,here,out)
        fv=fw/'Build/nx729jPkg/DEBUG_CLANGPDB/FV'
        b=(fv/'FVMAIN.Fv').read_bytes()
        check_fv.check((fv/'SILICIUM_UEFI.fd').read_bytes(),b)
        verify_fv(b)
        print('R4 DarwinBoot FFS marker present')
    else: raise ValueError('stage or verify')
