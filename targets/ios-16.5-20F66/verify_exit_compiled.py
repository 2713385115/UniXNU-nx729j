"""Verify the actual XNU compile work tree contains the single exit-trace
reader call inserted after nx729j-538-chosen. Read-only.

The XNU build under UniXNU/out/nx729j contains both a reference copy at
tree/refer/xnu/pexpert/gen/device_tree.c and the actual make work tree at
tree/.cache/xnu-work/pexpert/gen/device_tree.c (the compile diagnostic in
run #49 points at the latter). We require the actual .cache/xnu-work source
to contain exactly one nx_exit_channel_read definition and one call, and
report all other copies plus any device_tree.o[.json] records as evidence.
"""
from pathlib import Path
import hashlib
import os

work_root = Path.cwd() / 'UniXNU' / 'out' / 'nx729j'
all_hits = []
actual_hits = []
records = []
if work_root.is_dir():
    for dirpath, dirnames, filenames in os.walk(work_root, followlinks=True):
        norm = dirpath.replace('\\', '/')
        if 'device_tree.c' in filenames and norm.endswith('/pexpert/gen'):
            p = Path(dirpath) / 'device_tree.c'
            data = p.read_bytes()
            text = data.decode('utf-8', errors='replace')
            item = (p, text.count('static void nx_exit_channel_read'), text.count('nx_exit_channel_read();'), len(data), hashlib.sha256(data).hexdigest())
            all_hits.append(item)
            if norm.endswith('/tree/.cache/xnu-work/pexpert/gen'):
                actual_hits.append(item)
        for fn in filenames:
            if fn in ('device_tree.o', 'device_tree.o.json'):
                p = Path(dirpath) / fn
                records.append((p, p.stat().st_size, hashlib.sha256(p.read_bytes()).hexdigest()))

if len(actual_hits) != 1:
    raise SystemExit('NX729J exit-trace: expected exactly one actual compile work-tree device_tree.c under tree/.cache/xnu-work, found %d: %s' % (len(actual_hits), [str(h[0]) for h in actual_hits]))
p, defs, calls, nbytes, digest = actual_hits[0]
if defs != 1 or calls != 1:
    raise SystemExit('NX729J exit-trace: actual compile device_tree.c reader definition/call count not 1: %s defs=%d calls=%d' % (p, defs, calls))
resolved = p.resolve()
print('NX729J exit-trace actual compile input: %s resolved=%s read_definition=%d read_call=%d bytes=%d sha256=%s' % (p, resolved, defs, calls, nbytes, digest), flush=True)
for op, od, oc, ob, osha in all_hits:
    print('NX729J exit-trace built copy: %s resolved=%s read_definition=%d read_call=%d bytes=%d sha256=%s same_resolved_as_compile=%s' % (op, op.resolve(), od, oc, ob, osha, op.resolve() == resolved), flush=True)
if records:
    for rp, size, rsha in records:
        print('NX729J exit-trace object/record: %s bytes=%d sha256=%s' % (rp, size, rsha), flush=True)
else:
    print('NX729J exit-trace object/record: no device_tree.o[.json] found; actual compile-tree source check only (compile step success already recorded)', flush=True)
