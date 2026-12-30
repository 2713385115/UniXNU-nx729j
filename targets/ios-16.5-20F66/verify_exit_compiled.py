"""Verify the actual XNU source tree built by `unixnu build kernel` contains
the single exit-trace reader call inserted after nx729j-538-chosen. Read-only.
"""
from pathlib import Path
import hashlib

root = Path.cwd() / 'UniXNU' / 'out'
hits = []
if root.is_dir():
    for p in sorted(root.rglob('device_tree.c')):
        if not p.as_posix().endswith('/pexpert/gen/device_tree.c'):
            continue
        data = p.read_bytes()
        text = data.decode('utf-8', errors='replace')
        hits.append((p, text.count('static void nx_exit_channel_read'), text.count('nx_exit_channel_read();'), hashlib.sha256(data).hexdigest()))

if not hits:
    raise SystemExit('NX729J exit-trace: no build-tree pexpert/gen/device_tree.c under UniXNU/out')
bad = [h for h in hits if h[1] != 1 or h[2] != 1]
if bad:
    raise SystemExit('NX729J exit-trace: build-tree device_tree.c reader definition/call count not 1: ' + repr([(str(h[0]), h[1], h[2]) for h in bad]))
for p, defs, calls, digest in hits:
    print('NX729J exit-trace compiled input: %s read_definition=%d read_call=%d sha256=%s' % (p, defs, calls, digest))
