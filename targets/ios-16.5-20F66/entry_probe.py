"""Validate and instrument a temporary 20F66 kernel copy with the pinned UniXNU probe."""
import runpy
import struct
import subprocess
import sys

from empty_boot import sha
from verify import Q, git, need

PIN = '25133f30aa7927085cf3123da69ff5e459368d91f893c88cf9f14ab02c320a68'


def inspect_source(upstream):
    script = upstream/'scripts/patch-xnu-entry-probe.py'
    need(git(upstream, 'rev-parse', 'HEAD').decode().strip() == Q['unixnu_revision']
         and sha(script.read_bytes().replace(b'\r\n', b'\n')) == PIN, 'probe revision')
    return script


def layout(script, image):
    api = runpy.run_path(str(script), run_name='entry_probe_api')
    api['load_segments'](image)
    pc = api['unixthread_pc'](image)
    off = api['file_offset']
    def word(va):
        return struct.unpack_from('<I', image, off(va))[0]
    inst = word(pc)
    need(inst >> 26 == 5 and not (inst & (1 << 25)), 'expected forward entry branch')
    first = pc + 4 * (inst & 0x03ffffff)
    matches = [va for va in range(first, first+4096, 4)
               if word(va) == 0xd5181000 and word(va+4) == 0xd5033fdf and
               word(va+32) == 0xd2a00600 and word(va+36) == 0xd5181040]
    need(len(matches) == 1, 'expected one MMU transition')
    mmu = matches[0]
    caves = [pc + api['CAVES'][i] - api['ENTRY_VA'] for i in (1, 2)]
    need(caves == [pc+0x78, pc+0xd8] and caves[1]+96 <= first, 'probe layout')
    need(not any(image[off(caves[0]):off(caves[1])+96]), 'nonzero probe area')
    return pc, first, mmu, caves, off, api['branch']


def check(script, original, result):
    need(len(result) == len(original), 'probe size')
    pc, first, mmu, caves, off, branch = layout(script, original)
    restored = bytearray(result)
    def word(va):
        return struct.unpack_from('<I', result, off(va))[0]
    for site, cave, target, size in ((pc, caves[0], first, 92), (mmu, caves[1], mmu+4, 96)):
        need(word(site) == branch(site, cave) and
             word(cave+size-4) == branch(cave+size-4, target), 'probe branch mismatch')
        need(word(cave+size-8-(4 if site == mmu else 0)) == 0xd5033f9f, 'probe barrier')
        for address, length in ((site, 4), (cave, size)):
            i = off(address)
            restored[i:i+length] = original[i:i+length]
    need(word(caves[1]+88) == 0xd5181000 and restored == original, 'unexpected kernel changes')
    return dict(mode='entry-colors-no-reset', upstream_sha256=PIN, reset=False,
                original_sha256=sha(original), diagnostic_sha256=sha(result),
                entry_va=hex(pc), before_mmu_va=hex(mmu))


def instrument(upstream, tmp, image):
    script = inspect_source(upstream)
    work = tmp/'diagnostic-copy.macho'
    with work.open('xb') as out:
        out.write(image)
    subprocess.run([sys.executable, str(script), str(work), '--no-reset'], check=True)
    result = work.read_bytes()
    evidence = check(script, image, result)
    print("::notice::20F66 entry probe no-reset: original=" + evidence['original_sha256'] +
          " diagnostic=" + evidence['diagnostic_sha256'])
    return result, evidence
