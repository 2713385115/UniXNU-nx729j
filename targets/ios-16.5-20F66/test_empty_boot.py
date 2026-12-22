"""Exercise the pinned mkbootimg writer with synthetic data, not real firmware."""
import gzip
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from empty_boot import DTB, SHIM, PAGE, stage, validate, sha, need


def check(fw):
    with tempfile.TemporaryDirectory() as folder:
        t = Path(folder)
        stage(fw, t)
        tree = (t/DTB).read_bytes()
        need(b'0x315441464E584E55' not in (t/SHIM).read_bytes(), 'embedded path remains')
        fd = bytes(3 << 20)
        shim = bytearray(256)
        shim[56:60] = b'ARM\x64'
        struct.pack_into('<QQ', shim, 8, 0xA7100000, len(fd)+len(shim))
        kernel = gzip.compress(shim+fd, mtime=0) + tree
        (t/'kernel').write_bytes(kernel)
        (t/'empty').write_bytes(b'')
        subprocess.run([sys.executable, t/'Resources/Scripts/mkbootimg.py', '--kernel', t/'kernel',
                        '--ramdisk', t/'empty', '--header_version', '4', '-o', t/'test.img'], check=True)
        image = (t/'test.img').read_bytes()
        record = dict(header_version=4, shim_bytes=len(shim), ramdisk_bytes=0,
                      ramdisk_decoded_bytes=0, image_bytes=len(image), image_sha256=sha(image),
                      kernel_sha256=sha(kernel), dtb_sha256=sha(tree), fd_sha256=sha(fd),
                      selected_fd_sha256=sha(fd), hardware_tested=False)
        validate(image, fd, tree, record)
        for offset in (0, 12, 20, 40, 44, 1580, PAGE, PAGE+len(kernel)-1, len(image)-1):
            bad = bytearray(image)
            bad[offset] ^= 1
            try:
                validate(bad, fd, tree, dict(record, image_sha256=sha(bad)))
            except ValueError:
                continue
            raise AssertionError(offset)
        for key in ('dtb_sha256','selected_fd_sha256','image_sha256'):
            try:
                validate(image, fd, tree, dict(record, **{key: '0'*64}))
            except ValueError:
                continue
            raise AssertionError(key)
    print('Synthetic header and pinned mkbootimg: 12 negative checks passed')


if __name__ == '__main__':
    check(Path(sys.argv[1]).resolve())
