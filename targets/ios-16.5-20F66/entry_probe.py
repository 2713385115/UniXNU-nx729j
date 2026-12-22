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


def check_timing(original, result, pc, mmu, off, branch, restored):
    # The pinned script puts the third checkpoint at the first instruction
    # after the SCTLR read-back check, with its timer literal at byte 64.
    site, timer = mmu + 0x20, pc + 0x138
    pos = off(timer)
    need(not any(original[pos:pos+96]), 'post-MMU slot in use')
    need(struct.unpack_from('<I', result, off(site))[0] == branch(site, timer),
         'post-MMU checkpoint not selected')
    code = struct.unpack_from('<16IQ', result, pos)
    need(code[0] == 0xd2a00600 and code[1] == code[5] == 0xd53be021
         and code[2] == 0x580001c2 and code[4] == 0xd5033fdf
         and code[16] == 6 * 19200000, 'wrong post-MMU timer')
    need(code[8:10] == (0x52800120, 0x72b08000) and code[13] == 0xd4000003
         and code[14] == 0xd503205f and code[15] == 0x17ffffff,
         'unexpected PSCI reset sequence')
    restored[off(site):off(site)+4] = original[off(site):off(site)+4]
    restored[pos:pos+72] = original[pos:pos+72]
    return dict(mode='post-mmu-6s', reset=True, after_mmu_va=hex(site),
                reset_delay_seconds=6, assumed_counter_hz=19200000)


def check(script, original, result, *, mmu6=False):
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
    info = (check_timing(original, result, pc, mmu, off, branch, restored) if mmu6 else
            dict(mode='entry-colors-no-reset', reset=False))
    need(word(caves[1]+88) == 0xd5181000 and restored == original, 'unexpected kernel changes')
    return dict(**info, upstream_sha256=PIN,
                original_sha256=sha(original), diagnostic_sha256=sha(result),
                entry_va=hex(pc), before_mmu_va=hex(mmu))


def instrument(upstream, tmp, image, *, mmu6=False):
    script = inspect_source(upstream)
    work = tmp/'diagnostic-copy.macho'
    with work.open('xb') as out:
        out.write(image)
    opts = ['--reset-delay', '6'] if mmu6 else ['--no-reset']
    subprocess.run([sys.executable, str(script), str(work), *opts], check=True)
    result = work.read_bytes()
    evidence = check(script, image, result, mmu6=mmu6)
    label = "post-mmu-6s" if mmu6 else "no-reset"
    print(f"::notice::20F66 entry probe {label}: original=" + evidence['original_sha256'] +
          " diagnostic=" + evidence['diagnostic_sha256'])
    return result, evidence
