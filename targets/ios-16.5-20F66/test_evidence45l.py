"""Host fixtures only; run with python -I -B test_evidence45l.py."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evidence45l as ev


class Evidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.tree = self.root/'tree'
        self.obj = self.tree/'build'
        self.cwd = self.obj/'libkern/DEVELOPMENT'
        self.cwd.mkdir(parents=True)
        self.h = self.tree/'include/register_crypto.h'
        self.h.parent.mkdir()
        self.h.write_text('fake header content')
        self.dep = self.cwd/'register_crypto.d'
        self.rec = self.cwd/'register_crypto.o.json'
        self.rec.write_text(json.dumps(dict(file='register_crypto.c', directory=str(self.cwd),
            arguments=['clang', '-D', 'XNU_SOURCE_CORECRYPTO14=1',
                       '-UXNU_SOURCE_CORECRYPTO14','-DPRIVATE=do_not_publish']))+',\n')
        self.dep.write_text('register_crypto.o: register_crypto.c \\\n  ../../../include/register_crypto.h unlisted.h\nunlisted.h:\n')

    def collect(self):
        result = ev.unit_report('register_crypto', self.obj, self.tree)
        for value in ['do_not_publish', str(self.root), 'fake header content', 'unlisted.h']:
            self.assertNotIn(value, json.dumps(result))
        return result

    def test_present(self):
        r = self.collect()
        self.assertEqual(r['defines'], {'XNU_SOURCE_CORECRYPTO14':'undefined'})
        self.assertEqual(r['selected_headers'], {'include/register_crypto.h':ev.sha(self.h)})
        self.assertEqual(r['header_count'], 2)

    def test_absent(self):
        self.dep.rename(self.cwd/'saved')
        r = self.collect()
        self.assertEqual((r['record'],r['deps']), ('present','unavailable'))
        self.assertEqual(ev.unit_report('startup',self.obj,self.tree)['record'],'unavailable')

    def test_wrong_unit(self):
        self.dep.write_text('wrong.o: ../../../include/register_crypto.h')
        self.assertEqual(self.collect()['deps'], 'unavailable')
        self.rec.write_text('{}')
        self.assertEqual(self.collect()['record'],'invalid')

    def test_outside(self):
        (self.root/'crypto.h').write_text('external')
        self.dep.write_text('register_crypto.o: ../../../../crypto.h')
        self.assertEqual(self.collect()['unresolved_selected'], 1)
        self.assertEqual(self.collect()['selected_headers'], {})

    def test_ambiguous(self):
        another = self.obj/'other/DEVELOPMENT'
        another.mkdir(parents=True)
        (another/self.rec.name).write_text('{}')
        self.assertEqual(self.collect()['record'], 'ambiguous')

    def test_flags(self):
        r = ev.config('CONFIG_OTHER=private\nCONFIG_XNU_NATIVE_AES=n\n'
                      'CONFIG_XNU_CRYPTO_BOOTSTRAP="prelinked"\nCONFIG_XNU_NATIVE_UFS=unexpected')
        self.assertEqual(r['XNU_NATIVE_AES'],'n')
        self.assertEqual(r['XNU_CRYPTO_BOOTSTRAP'],'prelinked')
        self.assertEqual(r['XNU_NATIVE_UFS'],'unavailable')
        self.assertNotIn('private',json.dumps(r))

    def test_binding(self):
        fixture = {'components':['com.apple.example'], 'interfaces':[]}
        data = dict.fromkeys(ev.QUAL,False)
        data.update(candidate_sha256=ev.sha(self.h),candidate_bytes=self.h.stat().st_size,
                    components=fixture['components'],kernel_interfaces=[],bindings=[{'private':42}])
        r = ev.summarize(data,self.h,fixture)
        self.assertEqual(r['binding_count'],1)
        self.assertNotIn('private',json.dumps(r))
        for changes in [dict(abi_qualified=True),dict(candidate_sha256='bad'),dict(components=[])]:
            with self.assertRaises(ValueError):
                ev.summarize(data|changes,self.h,fixture)


    def test_complete(self):
        from unittest.mock import patch
        q = json.loads((ev.HERE/'qualification.json').read_bytes())
        spec = ev.tomllib.loads((ev.HERE/'profile.toml.in').read_text())
        src = spec['os']['xnu_revision']
        u = self.root/'checkout'
        work = u/'out/nx729j/ios-16.5-20F66/nx729j'
        target = work/'kernel/kernel.macho'
        target.parent.mkdir(parents=True)
        target.write_bytes(b'fixture only')
        (work/'.config').write_text('CONFIG_XNU_NATIVE_AES=n\nCONFIG_OTHER=redacted\n')
        rec = dict.fromkeys(ev.QUAL, False)
        rec.update(candidate_sha256=ev.sha(target), candidate_bytes=target.stat().st_size,
                   original_sha256=spec['kernel']['prelink']['kernelcache_sha256'],
                   components=q['prelink_inventory']['components'],
                   kernel_interfaces=q['prelink_inventory']['interfaces'], extra='redacted')
        target.with_suffix('.json').write_text(json.dumps(rec))
        tree = work/'tree'
        folder = (tree/spec['kernel']['prelink']['kernel']).parent/'libkern/DEVELOPMENT'
        folder.mkdir(parents=True)
        (folder/'register_crypto.h').write_text('private fixture')
        (folder/self.dep.name).write_text('register_crypto.o: register_crypto.c register_crypto.h')
        (folder/self.rec.name).write_text(json.dumps(dict(file='register_crypto.c',
            directory=str(folder), arguments=['clang','-DXNU_NATIVE_AES=0'])))
        with patch.object(ev, 'head', return_value=src), patch.dict(ev.os.environ,
                GITHUB_RUN_ID='123', GITHUB_SHA=src), patch.object(ev.subprocess,
                'check_output', return_value='Apple clang version 17.0.0 (test)'):
            out = ev.collect(u)
            self.assertEqual(out['units']['register_crypto']['deps'], 'present')
            self.assertEqual(out['units']['prng_random']['deps'], 'unavailable')
            self.assertEqual(out['sdk_clang_version'], '17.0.0')
            self.assertEqual(out['merged_config']['XNU_NATIVE_AES'],'n')
            self.assertNotIn('redacted', json.dumps(out))
            self.assertNotIn('private fixture', json.dumps(out))
            with patch.dict(ev.os.environ,GITHUB_SHA='0'*40),self.assertRaises(ValueError):
                ev.collect(u)

if __name__ == '__main__':
    unittest.main()
