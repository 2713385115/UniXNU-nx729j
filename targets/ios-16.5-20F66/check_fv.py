"""Check the board's DEBUG FD and separate, uncompressed FVMAIN build output."""
import hashlib
from pathlib import Path
import struct
import sys
import uuid

# GUIDs from the pinned UniXNUPkg and DarwinBoot INF files; PI FFS type.
MODULES = {
    'UniXNU': ('9B665204-A133-47A2-9396-9E2B370A4E25', 9),
    'UniXNUDxe': ('29B950CF-586D-49EA-9D71-F88645CCDAF6', 7),
    'UniXNURamDiskDxe': ('75CA63AD-FBAE-4A06-92A0-F937C671251D', 7),
    'DarwinBoot': ('1B64AF87-8415-4B57-9B16-680D70913B9F', 7),
}
WRAPPER = '9E21FD93-9C72-4C15-8C4B-E77F1DB2D792'


def need(ok, why):
    if not ok:
        raise ValueError(why)


def volume(data):
    # PI firmware volume header, then 8-byte aligned FFS records.
    size = len(data)
    need(size >= 72 and data[40:44] == b'_FVH' and data[55] == 2, 'FV signature')
    need(struct.unpack_from('<Q', data, 32)[0] == size, 'FV length')
    header = struct.unpack_from('<H', data, 48)[0]
    need(72 <= header <= size and header % 2 == 0, 'FV header size')
    need(sum(struct.unpack_from(f'<{header//2}H', data)) % 65536 == 0, 'FV checksum')
    ptr = (header + 7) & ~7
    records = []
    while ptr + 24 <= size:
        item = data[ptr:ptr+24]
        if item == b'\xff' * 24:
            break
        # Only ordinary FFS files can fit this board's volumes.
        length = int.from_bytes(item[20:23], 'little')
        need(not item[19] & 1 and 24 <= length <= size - ptr, 'FFS length')
        need((sum(item) - item[17] - item[23]) % 256 == 0, 'FFS header checksum')
        records.append((str(uuid.UUID(bytes_le=item[:16])).upper(), item[18]))
        ptr = (ptr + length + 7) & ~7
    need(all(b == 255 for b in data[ptr:]), 'FV free space')
    return records, max(0, size - ptr)


def check(fd, main):
    need(len(fd) == 0x300000, 'FD size')
    outer, free = volume(fd)
    need(outer.count((WRAPPER, 11)) == 1, 'missing compact FV image')
    inner, _ = volume(main)
    for name, (guid, kind) in MODULES.items():
        need([t for g, t in inner if g == guid] == [kind], 'missing or duplicate '+name)
    return free


if __name__ == '__main__':
    directory = Path(sys.argv[1])/'Build/nx729jPkg/DEBUG_CLANGPDB/FV'
    try:
        fd = (directory/'SILICIUM_UEFI.fd').read_bytes()
        main = (directory/'FVMAIN.Fv').read_bytes()
        free = check(fd, main)
    except (OSError, ValueError) as exc:
        message = str(exc) if type(exc) is ValueError else 'missing FD or FVMAIN'
        print('::error::NX729J firmware: '+message)
        raise SystemExit(1)
    print(f'::notice::NX729J DEBUG FD: {len(fd)} bytes, trailing free {free}, '
          f'SHA-256 {hashlib.sha256(fd).hexdigest()}')
    print(f'::notice::FVMAIN: {len(main)} bytes, 4 required FFS modules present; no boot test')
