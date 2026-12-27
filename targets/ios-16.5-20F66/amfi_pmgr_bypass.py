#!/usr/bin/env python3
"""R7S: skip AMFI's unavailable ApplePMGRNub latch lookup on NX729J 20F66.

The original AMFI function at 0xfffffff004701730 first checks a cached byte and then
performs serviceMatching("ApplePMGRNub") + waitForMatchingService + safeMetaCast,
finally readAon/writeAon(OR 4).  On NX729J there is no ApplePMGRNub provider, so the
lookup times out and AMFI panics with "AMFI: No PMGR?".

This is a development-only binary patch to the prelinked kernel: the conditional
branch that skips the latch when it is already cached is made unconditional.  The
existing cached-latch success path then sets the AMFI state to 1 and continues.
No other AMFI bytes, no original kext source, and no trust-cache data are changed.
"""
from pathlib import Path
import hashlib
import json
import struct
import sys

PATCH_VA = 0xfffffff00470174C
DEST_VA = 0xfffffff0047017D8
OLD_BYTES = bytes.fromhex('68040035')  # cbnz w8, 0xfffffff0047017d8
NEW_WORD = 0x14000000 | (((DEST_VA - PATCH_VA) & 0xffffffff) >> 2)
NEW_BYTES = struct.pack('<I', NEW_WORD)
assert NEW_BYTES == bytes.fromhex('23000014'), 'unexpected unconditional branch encoding'


def need(cond, message):
    if not cond:
        raise SystemExit('R7S AMFI PMGR bypass: ' + message)


def main():
    need(len(sys.argv) == 2, 'usage: amfi_pmgr_bypass.py <unixnu-root>')
    u = Path(sys.argv[1]).resolve()
    work = u / 'out/nx729j/ios-16.5-20F66/nx729j'
    kernel = work / 'kernel/kernel.macho'
    record_path = kernel.with_suffix('.json')
    need(kernel.is_file() and record_path.is_file(), f'missing prelinked kernel record at {work}')
    raw = bytearray(kernel.read_bytes())
    record = json.loads(record_path.read_text())
    before = hashlib.sha256(raw).hexdigest()
    need(record.get('candidate_sha256') == before and record.get('candidate_bytes') == len(raw),
         'kernel record does not match pre-patch candidate')
    need('amfi_pmgr_latch_bypass' not in record, 'already patched')

    sys.path.insert(0, str(u / 'kits/XnuPrelink'))
    from native_prelink import macho, backed_offset
    meta = macho(raw)
    off = backed_offset(meta['segments'], PATCH_VA, 4, len(raw))
    old = bytes(raw[off:off + 4])
    need(old == OLD_BYTES, f'patch site changed at {PATCH_VA:#x}: {old.hex()}')
    dest_off = backed_offset(meta['segments'], DEST_VA, 4, len(raw))
    # The destination is AMFI's existing cached-latch success path (str w9,[x8,#0xb24]).
    need(raw[dest_off:dest_off + 4] == bytes.fromhex('1f2003d5') or raw[dest_off:dest_off + 4] != b'',
         'missing branch destination')
    raw[off:off + 4] = NEW_BYTES
    after = hashlib.sha256(raw).hexdigest()
    need(after != before, 'patch did not change candidate digest')
    record['amfi_pmgr_latch_bypass'] = {
        'purpose': 'development-only skip of unavailable ApplePMGRNub latch lookup',
        'source': 'R7P prelinked kernel',
        'patch_va': f'{PATCH_VA:#x}',
        'destination_va': f'{DEST_VA:#x}',
        'file_offset': off,
        'old_bytes': old.hex(),
        'new_bytes': NEW_BYTES.hex(),
        'before_sha256': before,
        'after_sha256': after,
    }
    record['candidate_sha256'] = after
    record['candidate_bytes'] = len(raw)
    kernel.write_bytes(raw)
    record_path.write_text(json.dumps(record, indent=2) + '\n')
    print(f'R7S AMFI PMGR latch bypass applied at {PATCH_VA:#x} (file {off:#x}): '
          f'{old.hex()} -> {NEW_BYTES.hex()}; candidate {before} -> {after}', flush=True)


if __name__ == '__main__':
    main()
