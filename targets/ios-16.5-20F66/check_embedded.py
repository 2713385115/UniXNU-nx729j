"""Check the actual compact NX729J firmware from the local, empty v4 image."""
import argparse
import json
import lzma
from pathlib import Path
import struct
import uuid
import zlib

import check_fv as fv
from empty_boot import IMAGE, META, PAGE, verify_local, need, sha

GUIDED = 'EE4E5898-3914-4259-9D6E-DC7BD79403CF'
# Expected IDs for this pinned firmware, not a generic UEFI parser.
REQUIRED = {**fv.MODULES, **{k:(v,7) for k,v in {
    'DiskIoDxe':'6B38F7B4-AD98-40E9-9093-ACA2B5A253C4',
    'PartitionDxe':'1FA1F39E-FEFF-4AAE-BD7B-38A070A3B609',
    'Fat':'961578FE-B6B7-44C3-AF35-6BC705CD2B1F',
    'UFSDxe':'0D35CD8E-97EA-4F9A-96AF-0F0D89F76567',
    'BdsDxe':'6D33944A-EC75-4855-A54D-809C75241F6C',
    'GraphicsConsoleDxe':'CCCB0C28-4B24-11D5-9A5A-0090273FC14D',
    'SimpleFbDxe':'DCFD1E6D-788D-4FFC-8E1B-CA2F75651A92',
    'ButtonsDxe':'5BD181DB-0487-4F1A-AE73-820E165611B3',
    'RamManagerDxe':'F4C010C0-96F1-4B49-BFDA-E982B807F44E',
}.items()}}


def guid(data):
    return str(uuid.UUID(bytes_le=data[:16])).upper()


def u24(data):
    return int.from_bytes(data[:3], 'little')


def files(data):
    entries, _ = fv.volume(data)
    pos = (struct.unpack_from('<H',data,48)[0]+7)&~7
    for ident, kind in entries:
        length = u24(data[pos+20:pos+23])
        yield ident, kind, data[pos+24:pos+length]
        pos = (pos+length+7)&~7


def unpack(section):
    need(len(section) >= 37 and u24(section) == len(section) and section[3] == 2,
         'compact section')
    need(guid(section[4:20]) == GUIDED and struct.unpack_from('<HH', section, 20) == (24,1),
         'unexpected LZMA wrapper')
    declared, = struct.unpack_from('<Q',section,29)
    need(80 <= declared <= 16 << 20, 'unpacked bound')
    dec = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE,memlimit=64 << 20)
    data = dec.decompress(section[24:], max_length=declared+1)
    need(dec.eof and not dec.unused_data and len(data) == declared, 'LZMA extent')
    # EDK2 generated four-byte alignment section followed by FV_IMAGE.
    need(data[:4] == bytes([4,0,0,0x19]) and data[7] == 0x17 and
         u24(data[4:]) == len(data)-4, 'FV_IMAGE bounds')
    return data[8:]


def verify_driver(payload, name, kind):
    pos, names, binaries = 0, [], []
    while pos < len(payload):
        n = u24(payload[pos:])
        need(4 <= n <= len(payload)-pos, 'driver section bounds')
        part = payload[pos+4:pos+n]
        if payload[pos+3] == 0x15:
            names.append(part.decode('utf-16le').rstrip('\0'))
        if payload[pos+3] == 0x10:
            binaries.append(part)
        pos = (pos+n+3)&~3
    need(names == [name] and len(binaries) == 1, 'unexpected driver sections: '+name)
    pe = binaries[0]
    need(len(pe) >= 64 and pe[:2] == b'MZ', 'missing PE: '+name)
    off, = struct.unpack_from('<I',pe,60)
    need(off+94 <= len(pe) and pe[off:off+6] == b'PE\0\0\x64\xaa' and
         struct.unpack_from('<H',pe,off+24)[0] == 0x20b and
         struct.unpack_from('<H',pe,off+92)[0] == (10 if kind == 9 else 11), 'PE type: '+name)


def check_logger(main):
    rows = list(files(main))
    plugin = '8D4E7F50-3A2C-4C9A-9E1B-50C4C8472D41'
    protocol = uuid.UUID('434f695c-ef26-4a12-9eba-ddef0097497c').bytes_le
    exporters = [(k,v) for g,k,v in rows if g == plugin]
    need(len(exporters) == 1 and exporters[0][0] == 7, 'missing or duplicate AdvancedLogDxe')
    verify_driver(exporters[0][1], 'AdvancedLogDxe', 7)
    need(protocol in exporters[0][1], 'missing logger dependency')
    cores = [v for _,k,v in rows if k == 5]
    need(len(cores) == 1 and protocol in cores[0], 'DXE Core lacks logger protocol')
    for name in ('UniXNU', 'UniXNUDxe', 'UniXNURamDiskDxe'):
        ident, kind = REQUIRED[name]
        clients = [v for g,k,v in rows if (g,k) == (ident,kind)]
        need(len(clients) == 1 and protocol in clients[0], 'logger client: '+name)


def inspect(fd, expected, logger=False):
    compact, = [v for g,k,v in files(fd) if (g,k)==(fv.WRAPPER,11)]
    main = unpack(compact)
    need(sha(main) == expected, 'embedded FVMAIN differs from same-build output')
    free = fv.check(fd, main)
    if logger:
        check_logger(main)
    rows = list(files(main))
    for name, (ident,kind) in REQUIRED.items():
        parts = [(k,v) for g,k,v in rows if g == ident]
        need(len(parts)==1 and parts[0][0]==kind,'wrong FFS: '+name)
        verify_driver(parts[0][1],name,kind)
    return dict(embedded_fvmain_bytes=len(main), embedded_fvmain_sha256=sha(main),
                matches_same_build_fvmain=True, outer_free_bytes=free, ffs_entries=len(rows),
                verified_arm64_pe=list(REQUIRED),
                advanced_log_plugin_present=any(g=='8D4E7F50-3A2C-4C9A-9E1B-50C4C8472D41' for g,_,_ in rows))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('--sha256',required=True)
    p.add_argument('--report',type=Path)
    p.add_argument('--require-logger',action='store_true')
    args=p.parse_args()
    need(verify_local(args.folder)==args.sha256,'different image')
    image=(args.folder/IMAGE).read_bytes()
    meta=json.loads((args.folder/META).read_bytes())
    need(sha(image)==args.sha256,'image changed')
    decoder=zlib.decompressobj(31)
    data=decoder.decompress(image[PAGE:],(3<<20)+65536)
    need(decoder.eof and len(data)==meta['shim_bytes']+(3<<20),'shim extent')
    fd=data[meta['shim_bytes']:]
    need(sha(fd)==meta['fd_sha256'],'FD changed')
    result=inspect(fd,meta['separate_fvmain_sha256'],logger=args.require_logger)
    if args.require_logger:
        result['logger_linkage_checked']=True
    result.update(device='NX729J', run_id=meta['run_id'],revision=meta['revision'],
                  image_sha256=args.sha256,signature_placeholder=True,xnu_included=False,
                  hardware_tested=False,storage_validated=False)
    report=json.dumps(result,indent=2)+'\n'
    if args.report:
        with args.report.open('xb') as f:
            f.write(report.encode())
    print(report)


if __name__=='__main__':
    main()
