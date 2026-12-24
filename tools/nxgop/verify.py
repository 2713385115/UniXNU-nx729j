import struct,sys
from pathlib import Path
b=Path(sys.argv[1]).read_bytes()
def check(ok,msg):
    if not ok: raise SystemExit(msg)
def read(fmt,pos):
    return struct.unpack_from("<"+fmt,b,pos)[0]
check(b[:2]==b"MZ","missing DOS header")
pe=read("I",60)
check(b[pe:pe+4]==b"PE\0\0","missing PE header")
check(read("H",pe+4)==0xaa64,"not ARM64")
opt=pe+24
check(read("H",opt)==0x20b and read("H",opt+68)==10,"not PE32+ EFI application")
entry=read("I",opt+16)
table=opt+read("H",pe+20)
for i in range(read("H",pe+6)):
    s=table+i*40
    vs,va,size,offset=struct.unpack_from("<4I",b,s+8)
    if va<=entry<va+min(vs,size) and offset+size<=len(b) and read("I",s+36)&0x20000000:
        print("ARM64 PE32+ EFI application, executable entry",hex(entry))
        break
else: raise SystemExit("bad entry")
