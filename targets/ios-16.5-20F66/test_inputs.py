"""Offline 20F66 volume-index and memory-boundary tests."""
import hashlib
from pathlib import Path
import struct
import sys
import tempfile
import unittest

import volume_index as v
import window_bounds as w

if __name__ == '__main__':
    sys.path.insert(0, str(Path(sys.argv.pop(1)).resolve()/'scripts'))


class ChosenMethod(unittest.TestCase):
    def test_exact_method(self):
        from verify import check_image4_method
        path, key = '/device-tree/chosen', 'crypto-hash-method'
        valid = b'sha2-384\0'
        check_image4_method({path: {key: valid}})
        for value in (None, b'', valid[:-1], valid+b'\0', valid+b'x', b'unknown\0'):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'crypto-hash-method'):
                check_image4_method({path: {} if value is None else {key: value}})

    def test_duplicate(self):
        from verify import read_apple
        prop = struct.pack('<32sI12s', b'crypto-hash-method', 9, b'sha2-384\0')
        with self.assertRaisesRegex(ValueError, 'duplicate crypto-hash-method'):
            read_apple(struct.pack('<II', 2, 0) + prop + prop)


class Volume(unittest.TestCase):
    def test_roots(self):
        data = bytes(229)
        digest = hashlib.sha384(data).digest()
        v.check_root(data, digest)
        with self.assertRaisesRegex(ValueError, 'digest'):
            v.check_root(b'x'+data[1:], digest)

    def test_index(self):
        from unixnu import udif, test_udif
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'synthetic.dmg'
            def check(data):
                return v.inspect_udif(lambda off, n: data[off:off+n], len(data))
            def disk(start):
                test_udif.write_udif(path, [('a', 0, [(udif.RAW, 2, bytes(1024))]),
                                            ('b', start, [(udif.ZERO_FILL, 1, b'')])])
                return bytearray(path.read_bytes())
            data = disk(2)
            self.assertEqual(check(data)['logical_bytes'], udif.Image(path).size)
            for first in (1, 3):
                with self.assertRaisesRegex(ValueError, 'gap or overlap'):
                    check(disk(first))
            for pos, value, msg in [(0xd8, len(data), 'metadata bounds'),
                                    (0x1ec, 7, 'total'), (0x20, 900, 'data bounds')]:
                bad = data.copy()
                struct.pack_into('>Q', bad, len(bad)-512+pos, value)
                with self.assertRaisesRegex(ValueError, msg):
                    check(bad)


class Memory(unittest.TestCase):
    def test_window(self):
        half = w.WINDOW//2
        self.assertEqual(w.capacity([(half, 2*half), (0, half)], 0), w.WINDOW)
        self.assertLess(w.capacity([(0, half), (half+4096, 2*half+4096)], 0), w.WINDOW)
        self.assertLess(w.capacity([(0, w.WINDOW)], 4096), w.WINDOW)
        self.assertLess(w.capacity([(4096, 4096+w.WINDOW)], 0), w.WINDOW)
        with self.assertRaisesRegex(ValueError, 'overlap'):
            w.capacity([(0, half), (half-4096, 2*half)], 0)
        with self.assertRaisesRegex(ValueError, 'bounds'):
            w.capacity([(1, half)], 0)


if __name__ == '__main__':
    unittest.main()
