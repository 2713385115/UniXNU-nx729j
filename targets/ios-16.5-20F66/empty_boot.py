"""Empty-ramdisk firmware transport check. No XNU, device access or deployment."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import zlib

from verify import HERE, Q, git, need

DEVICE = HERE.parents[1]
PINS = json.loads((DEVICE/'docs/pins.json').read_bytes())
DTB = 'Resources/DTBs/nx729j.dtb'
SHIM = 'BootShim/BootShim.S'
PAGE = 4096
LIMIT = 96 << 20


def sha(data):
    return hashlib.sha256(data).hexdigest()


def stage(fw, root):
    """Use a disposable, empty-only shim; never read past the end of the FD."""
    need(git(fw, 'rev-parse', 'HEAD').decode().strip() == PINS['uefi'], 'UEFI revision')
    for name in [DTB, SHIM, 'Resources/Configs/nx729j.toml', 'Resources/Scripts/mkbootimg.py']:
        data = git(fw, 'show', 'HEAD:'+name)
        if name == DTB:
            need(sha(data) == PINS['firmware_dtb_sha256'], 'firmware DTB')
        elif name == SHIM:
            # Upstream expects an optional UNXNFAT1 block after the FD. This
            # variant has no such storage. Keep mailbox clearing and cache sync.
            first = data.index(b'  ldr   x14, =FD_SIZE\n')
            last = data.index(b'_NoEmbeddedRd:\n', first)
            data = data[:first] + data[last:]
            need(b'str   x13, [x12, #16]\n_NoEmbeddedRd:\n  dc    cvac, x12' in data and
                 b'ldr   x15, [x14]' not in data and b'br    x5' in data, 'empty shim')
        path = root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def validate(image, fd, tree, record):
    need(len(fd) == 3 << 20 and sha(tree) == PINS['firmware_dtb_sha256'], 'firmware inputs')
    need(PAGE*2 < len(image) <= LIMIT and image[:8] == b'ANDROID!', 'image size or magic')
    n, ram, osver, header = struct.unpack_from('<4I', image, 8)
    version, = struct.unpack_from('<I', image, 40)
    sig, = struct.unpack_from('<I', image, 1580)
    need((ram, osver, header, version, sig) == (0, 0, 1584, 4, PAGE), 'v4 header')
    need(not any(image[24:40]+image[44:1580]+image[1584:PAGE]), 'header padding or args')
    end = PAGE+n
    need(0 < n and len(image) == ((end+PAGE-1)//PAGE+1)*PAGE and
         not any(image[end:]), 'v4 padding or signature placeholder')
    body = image[PAGE:end]
    decoder = zlib.decompressobj(16+zlib.MAX_WBITS)
    try:
        combined = decoder.decompress(body, len(fd)+65536)
    except zlib.error as exc:
        raise ValueError('invalid firmware gzip') from exc
    need(decoder.eof and decoder.unused_data == tree, 'gzip or appended DTB')
    size = len(combined)-len(fd)
    need(64 <= size < 65536 and size % 16 == 0 and combined[size:] == fd, 'shim and FD')
    need(combined[56:60] == b'ARM\x64' and
         struct.unpack_from('<QQ', combined, 8) == (0xA7100000, len(combined)), 'ARM64 header')
    expected = dict(header_version=4, shim_bytes=size, ramdisk_bytes=0,
                    ramdisk_decoded_bytes=0, image_bytes=len(image), image_sha256=sha(image),
                    kernel_sha256=sha(body), dtb_sha256=sha(tree), fd_sha256=sha(fd),
                    selected_fd_sha256=sha(fd), hardware_tested=False)
    for key, value in expected.items():
        need(record.get(key) == value, 'boot.json: '+key)
    return size


def run(u, board, fw):
    need(git(u, 'rev-parse', 'HEAD').decode().strip() == Q['unixnu_revision'], 'UniXNU revision')
    need(json.loads((DEVICE/'docs/stock.json').read_bytes())['boot_slot_mib'] == LIMIT >> 20,
         'stock geometry')
    fd = fw/'Build/nx729jPkg/DEBUG_CLANGPDB/FV/SILICIUM_UEFI.fd'
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        stub = tmp/'uefi-empty'
        stage(fw, stub)
        out = tmp/'empty.img'
        subprocess.run([sys.executable, u/'unixnu', 'bootimg', '-D', board,
                        '--os', 'ios-16.5-20F66', '--target', 'DEBUG', '--uefi', stub,
                        '--fd', fd, '--dtb', stub/DTB, '--ramdisk', 'none', '-o', out], check=True)
        image = out.read_bytes()
        record = json.loads((tmp/'boot.json').read_bytes())
        size = validate(image, fd.read_bytes(), (stub/DTB).read_bytes(), record)
        print(f'::notice::NX729J empty: v4 bytes={len(image)} shim={size} ramdisk=0 '
              f'sha256={sha(image)}; placeholder signature; host only; no artifact')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths', nargs=3, type=Path, metavar='PATH')
    args = parser.parse_args()
    try:
        run(*(p.resolve() for p in args.paths))
    except Exception as exc:
        label = str(exc) if type(exc) is ValueError else type(exc).__name__
        print('::error::Empty firmware check: '+label[:100])
        raise
