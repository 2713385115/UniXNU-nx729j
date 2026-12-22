"""Local-only export regression. All generated firmware bytes are synthetic and temporary."""
import gzip
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from unittest.mock import patch
import uuid

import check_fv
import empty_boot as eb


def fv(size, entries):
    header = bytearray(72)
    header[40:44] = b'_FVH'
    header[55] = 2
    struct.pack_into('<Q', header, 32, size)
    struct.pack_into('<H', header, 48, len(header))
    struct.pack_into('<H', header, 50, -sum(struct.unpack('<36H', header)) & 65535)
    for guid, kind in entries:
        item = bytearray(24)
        item[:16] = uuid.UUID(guid).bytes_le
        item[18], item[20] = kind, 24
        item[16] = -sum(item) & 255
        header.extend(item)
    return bytes(header).ljust(size, b'\xff')


def reject(op, reason):
    try:
        op()
    except ValueError as exc:
        eb.need(reason in str(exc), 'unexpected error: '+str(exc))
        return
    raise AssertionError('accepted: '+reason)


def test(fw):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        tree = eb.git(fw, 'show', 'HEAD:'+eb.DTB)
        fd = fv(3 << 20, [(check_fv.WRAPPER, 11)])
        main = fv(4096, check_fv.MODULES.values())
        shim = bytearray(224)
        shim[56:60] = b'ARM\x64'
        struct.pack_into('<QQ', shim, 8, 0xA7100000, len(fd)+len(shim))
        kernel = gzip.compress(shim+fd, mtime=0)+tree
        head = bytearray(4096)
        head[:8] = b'ANDROID!'
        struct.pack_into('<4I', head, 8, len(kernel), 0, 0, 1584)
        struct.pack_into('<I', head, 40, 4)
        struct.pack_into('<I', head, 1580, 4096)
        image = bytes(head)+kernel+bytes((-len(kernel)) % 4096+4096)
        record = dict(header_version=4, shim_bytes=len(shim), ramdisk_bytes=0,
                      ramdisk_decoded_bytes=0, image_bytes=len(image), image_sha256=eb.sha(image),
                      kernel_sha256=eb.sha(kernel), dtb_sha256=eb.sha(tree), fd_sha256=eb.sha(fd),
                      selected_fd_sha256=eb.sha(fd), hardware_tested=False, private_path='not-for-export')
        dest = root/'export'
        def export():
            return eb.retain(dest, image, fd, tree, record, main)
        with patch.dict(os.environ, {'CI':'1'}):
            reject(export, 'local export only')
        reject(lambda: eb.destination(eb.DEVICE/'forbidden-test-dir'), 'outside Git')
        reject(lambda: eb.retain(dest, image, fd, tree, record, fv(4096, [])), 'missing or duplicate')
        reject(lambda: eb.retain(dest, image, fd, tree, dict(record,image_sha256='bad'),main),
               'boot.json')
        eb.need(not dest.exists(), 'failed validation left a file')
        output = export()
        eb.need(output.read_bytes() == image, 'image changed')
        eb.need(set(p.name for p in dest.iterdir()) == {eb.IMAGE,eb.META,eb.SUMS}, 'extra file')
        eb.need('private_path' not in (dest/eb.META).read_text(), 'unsanitized field')
        reject(export, 'already exists')
        eb.need(eb.verify_local(dest) == eb.sha(image), 'readback after overwrite refusal')
        cli = subprocess.check_output([sys.executable, eb.__file__, '--verify-local', dest], text=True)
        eb.need(eb.sha(image) in cli, 'CLI verification')
        for name in (eb.IMAGE, eb.META, eb.SUMS):
            p = dest/name
            data = p.read_bytes()
            p.write_bytes(data[:-1])
            reject(lambda: eb.verify_local(dest), 'checksum mismatch')
            p.write_bytes(data)
        if '--sealed' in sys.argv:
            from nacl.public import PrivateKey
            from nacl.exceptions import CryptoError
            key = PrivateKey.generate()
            revision = 'a'*40
            blob = eb.seal(image, (dest/eb.META).read_bytes(), bytes(key.public_key).hex(), revision, '123')
            def unpack(data=blob, recipient=key, run_id='123', digest=eb.sha(image)):
                return eb.unseal(data, recipient, revision, run_id, digest)
            result, meta = unpack()
            saved = eb.save_local(root/'receiver', result, meta)
            eb.need(saved.read_bytes() == image, 'sealed round trip')
            reject(lambda: unpack(run_id='124'), 'different build')
            reject(lambda: unpack(digest='0'*64), 'different image')
            for badkey, badblob in [(key, blob[:-1]), (PrivateKey.generate(), blob)]:
                try:
                    unpack(badblob, badkey)
                except CryptoError:
                    continue
                raise AssertionError('accepted modified input or wrong key')
            print('Sealed round trip passed; wrong run, digest, key and truncation rejected.')
        bad = image[:12]+bytes([1])+image[13:]
        output.write_bytes(bad)
        (dest/eb.SUMS).write_bytes(eb.checksums(bad,(dest/eb.META).read_bytes()))
        reject(lambda: eb.verify_local(dest), 'v4 header')
    print('Local export and CLI readback passed; 9 refusal tests passed. Synthetic files discarded.')


if __name__ == '__main__':
    test(Path(sys.argv[1]).resolve())
