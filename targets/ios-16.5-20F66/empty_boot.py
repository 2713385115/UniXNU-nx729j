"""Empty-ramdisk firmware transport check. No XNU, device access or deployment."""
import argparse
import hashlib
import json
import os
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


IMAGE = 'NX729J-UEFI-empty-test.img'
META = 'manifest.json'
SUMS = 'SHA256SUMS'


def destination(path):
    need(not os.getenv('CI') and not os.getenv('GITHUB_ACTIONS'), 'local export only')
    need(not path.is_symlink() and not path.exists(), 'output already exists')
    path = path.resolve()
    need(path.parent.is_dir(), 'create the parent directory first')
    need(not str(path).startswith(chr(92)*2), 'network destination')
    need(not any((p/'.git').exists() for p in path.parents), 'use a folder outside Git')
    return path


def checksums(image, manifest):
    return (f'{sha(image)}  {IMAGE}\n{sha(manifest)}  {META}\n').encode()


def verify_local(folder):
    import check_fv
    need(not folder.is_symlink() and folder.is_dir(), 'missing local folder')
    def load(name, limit):
        p = folder/name
        need(p.is_file() and not p.is_symlink() and 0 < p.stat().st_size <= limit, 'bad '+name)
        return p.read_bytes()
    raw = load(META, 8192)
    image = load(IMAGE, LIMIT)
    need(load(SUMS, 512) == checksums(image, raw), 'local checksum mismatch')
    record = json.loads(raw)
    need(record['device'] == 'NX729J' and record['uefi_revision'] == PINS['uefi']
         and record['unixnu_revision'] == Q['unixnu_revision']
         and record['signature_placeholder'] is True and record['xnu_included'] is False
         and record['hardware_tested'] is False, 'unexpected manifest')
    need(len(image) >= PAGE and image[:8] == b'ANDROID!', 'bad image')
    length, = struct.unpack_from('<I', image, 8)
    need(0 < length <= len(image)-PAGE, 'bad kernel length')
    decoder = zlib.decompressobj(16+zlib.MAX_WBITS)
    combined = decoder.decompress(image[PAGE:PAGE+length], (3 << 20)+65536)
    need(decoder.eof and len(combined) > 3 << 20, 'truncated firmware')
    fd = combined[-(3 << 20):]
    validate(image, fd, decoder.unused_data, record)
    outer, free = check_fv.volume(fd)
    need(outer.count((check_fv.WRAPPER, 11)) == 1 and free == record['fd_free_bytes'],
         'firmware wrapper')
    return sha(image)


def manifest(image, fd, tree, record, main):
    import check_fv
    validate(image, fd, tree, record)
    free = check_fv.check(fd, main)
    keys = ('image_bytes','image_sha256','fd_sha256','selected_fd_sha256','dtb_sha256',
            'kernel_sha256','header_version','ramdisk_bytes','ramdisk_decoded_bytes',
            'shim_bytes','hardware_tested')
    meta = {k: record[k] for k in keys}
    meta.update(device='NX729J', unixnu_revision=Q['unixnu_revision'], uefi_revision=PINS['uefi'],
                signature_placeholder=True, xnu_included=False, fd_free_bytes=free,
                separate_fvmain_sha256=sha(main))
    raw = (json.dumps(meta, indent=2, sort_keys=True)+'\n').encode()
    return raw


def retain(path, image, fd, tree, record, main):
    destination(path)
    raw = manifest(image, fd, tree, record, main)
    return save_local(path, image, raw)


def save_local(path, image, raw):
    path = destination(path)
    # Reserve a new private directory. Never replace existing files. SUMS is last.
    path.mkdir(mode=0o700)
    for name, data in [(IMAGE, image), (META, raw), (SUMS, checksums(image, raw))]:
        with (path/name).open('xb') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    need(verify_local(path) == sha(image), 'local readback')
    return path/IMAGE


def seal(image, raw, recipient, revision, run_id):
    import re
    from nacl.public import PublicKey, SealedBox
    need(re.fullmatch('[0-9a-f]{64}', recipient), 'recipient public key')
    need(re.fullmatch('[0-9a-f]{40}', revision) and run_id.isdecimal(), 'CI provenance')
    meta = json.loads(raw)
    meta.update(revision=revision, run_id=run_id)
    header = json.dumps(meta, sort_keys=True, separators=(',', ':')).encode()
    return SealedBox(PublicKey(bytes.fromhex(recipient))).encrypt(header+b'\n'+image)


def unseal(blob, key, revision, run_id, expected_digest):
    from nacl.public import SealedBox
    need(0 < len(blob) <= LIMIT+8192, 'sealed file size')
    header, image = SealedBox(key).decrypt(blob).split(b'\n', 1)
    need(len(header) < 8192, 'sealed header size')
    meta = json.loads(header)
    need(meta['run_id'] == run_id and meta['revision'] == revision, 'different build')
    need(sha(image) == meta['image_sha256'] == expected_digest, 'different image')
    return image, (json.dumps(meta, indent=2, sort_keys=True)+'\n').encode()


def run(u, board, fw, keep=None, sealed=False):
    if keep is not None:
        destination(keep)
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
        if sealed:
            need(os.getenv('GITHUB_ACTIONS') == 'true' and keep is None, 'Actions only')
            revision = git(DEVICE,'rev-parse','HEAD').decode().strip()
            need(revision == os.environ['GITHUB_SHA'], 'checkout revision')
            subject = git(DEVICE,'log','-1','--format=%s').decode().strip()
            prefix = '[sealed-20f66] '
            need(subject.startswith(prefix), 'export not requested')
            raw = manifest(image, fd.read_bytes(), (stub/DTB).read_bytes(), record,
                           fd.with_name('FVMAIN.Fv').read_bytes())
            ciphertext = seal(image, raw, subject[len(prefix):], revision, os.environ['GITHUB_RUN_ID'])
            with Path('NX729J-UEFI.sealed').open('xb') as output:
                output.write(ciphertext)
            print(f'::notice::NX729J sealed: v4 bytes={len(image)} shim={size} ramdisk=0 '
                  f'sha256={sha(image)}; placeholder signature; ciphertext only')
            return
        if keep is not None:
            result = retain(keep, image, fd.read_bytes(), (stub/DTB).read_bytes(), record,
                            fd.with_name('FVMAIN.Fv').read_bytes())
            print(f'Local only: {result}; sha256={sha(image)}; placeholder signature; untested')
            return
        print(f'::notice::NX729J empty: v4 bytes={len(image)} shim={size} ramdisk=0 '
              f'sha256={sha(image)}; placeholder signature; host only; no artifact')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths', nargs='*', type=Path, metavar='PATH')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--keep-local', type=Path, metavar='NEW_DIR',
                      help='save only after validation, outside Git and CI')
    mode.add_argument('--verify-local', type=Path, metavar='DIR',
                      help='check a saved image offline without building it')
    mode.add_argument('--seal-ci', action='store_true', help='explicit encrypted Actions export')
    args = parser.parse_args()
    try:
        if args.verify_local is not None:
            if args.paths:
                parser.error('verification only takes a local export directory')
            print('Local readback OK; placeholder signature; sha256='+verify_local(args.verify_local))
        else:
            if len(args.paths) != 3:
                parser.error('expected UniXNU, staged board and firmware directories')
            run(*(p.resolve() for p in args.paths), keep=args.keep_local, sealed=args.seal_ci)
    except Exception as exc:
        label = str(exc) if type(exc) is ValueError else type(exc).__name__
        print('::error::Empty firmware check: '+label[:100])
        raise
