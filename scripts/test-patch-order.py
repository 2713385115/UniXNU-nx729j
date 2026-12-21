"""Offline tests for LF, CRLF, content drift and patch order."""
import hashlib
from pathlib import Path
import runpy
import tempfile
import unittest

check_order = runpy.run_path(str(Path(__file__).with_name('verify-host.py')))['check_patch_order']


class PatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.paths = [Path(tmp.name, x+'.patch') for x in ('first','second')]
        self.expected = []
        for path in self.paths:
            data = ('--- '+path.stem+'\n+++ target\n+line\n').encode()
            path.write_bytes(data)
            self.expected.append(dict(file=path.name, sha256=hashlib.sha256(data).hexdigest()))

    def test_lf_and_crlf(self):
        check_order(self.paths,self.expected)
        for p in self.paths:
            p.write_bytes(p.read_bytes().replace(b'\n',b'\r\n'))
        check_order(self.paths,self.expected)

    def test_changed_diff(self):
        first=self.paths[0]
        first.write_bytes(first.read_bytes().replace(b'+line',b'+line '))
        with self.assertRaisesRegex(ValueError,'#1 first.patch'):
            check_order(self.paths,self.expected)

    def test_order_and_length(self):
        for paths in (self.paths[::-1],self.paths[:-1],self.paths*2):
            with self.assertRaises(ValueError):
                check_order(paths,self.expected)


if __name__ == '__main__':
    unittest.main()
