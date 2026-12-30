"""Verify the actual XNU source tree built by `unixnu build kernel` contains
the single exit-trace reader call inserted after nx729j-538-chosen. Read-only.

Only the target build work tree under UniXNU/out/nx729j is searched, with
symlinked work directories followed (the actual compile source is under
tree/.cache/xnu-work/pexpert/gen/device_tree.c). Pristine feed sources under
UniXNU/out/feeds are not compiled inputs and must not be counted.
"""
from pathlib import Path
import hashlib
import os

work_root = Path.cwd() / 'UniXNU' / 'out' / 'nx729j'
hits = []
records = []
if work_root.is_dir():
    for dirpath, dirnames, filenames in os.walk(work_root, followlinks=True):
        norm = dirpath.replace('\\', '/')
        if 'device_tree.c' in filenames and norm.endswith('/pexpert/gen'):
            p = Path(dirpath) / 'device_tree.c'
            data = p.read_bytes()
            text = data.decode('utf-8', errors='replace')
            hits.append((p, text.count('static void nx_exit_channel_read'), text.count('nx_exit_channel_read();'), len(data), hashlib.sha256(data).hexdigest()))
        for fn in filenames:
            if fn in ('device_tree.o', 'device_tree.o.json'):
                p = Path(dirpath) / fn
                records.append((p, p.stat().st_size, hashlib.sha256(p.read_bytes()).hexdigest()))

if len(hits) != 1:
    raise SystemExit('NX729J exit-trace: expected exactly one built pexpert/gen/device_tree.c under UniXNU/out/nx729j, found %d: %s' % (len(hits), [str(h[0]) for h in hits]))
p, defs, calls, nbytes, digest = hits[0]
if defs != 1 or calls != 1:
    raise SystemExit('NX729J exit-trace: built device_tree.c reader definition/call count not 1: %s defs=%d calls=%d' % (p, defs, calls))
print('NX729J exit-trace compiled input: %s read_definition=%d read_call=%d bytes=%d sha256=%s' % (p, defs, calls, nbytes, digest), flush=True)
if records:
    for p, size, digest in records:
        print('NX729J exit-trace object/record: %s bytes=%d sha256=%s' % (p, size, digest), flush=True)
else:
    print('NX729J exit-trace object/record: no device_tree.o[.json] found; source call-site check only', flush=True)
