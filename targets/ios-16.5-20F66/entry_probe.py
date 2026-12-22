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


def vm_call(api, image, *, pe12=False, serial9=False, console9=False):
    # Read this exact Mach-O's LC_SYMTAB; no site addresses from a previous build.
    i, table = 32, None
    for _ in range(struct.unpack_from('<I', image, 16)[0]):
        cmd, size = struct.unpack_from('<II', image, i)
        need(8 <= size <= len(image)-i, 'load command size')
        if cmd == 2:
            need(size == 24 and table is None, 'one LC_SYMTAB')
            table = struct.unpack_from('<4I', image, i+8)
        i += size
    need(table is not None, 'missing kernel symbols')
    start, count, strings, length = table
    need(start+16*count <= len(image) and strings+length <= len(image), 'symbols outside kernel')
    symbols = {}
    for pos in range(start, start+16*count, 16):
        at, kind, _, _, va = struct.unpack_from('<IBBHQ', image, pos)
        if kind & 0xe0 or kind & 0x0e != 0x0e or not va:
            continue
        need(at < length, 'string offset')
        name = image[strings+at:image.index(0, strings+at, strings+length)]
        if name:
            symbols.setdefault(va, name.decode('utf8', 'replace'))
    for name in ('_arm_init', '_arm_vm_init'):
        need(list(symbols.values()).count(name) == 1, 'nonunique '+name)
    api['load_segments'](image)
    def locate(name, occurrence=1):
        return api['find_call'](image, symbols, '_arm_init', name, occurrence)
    vm = locate('_arm_vm_init')
    need(sum((pe12, serial9, console9)) <= 1, 'one timed call')
    if not (pe12 or serial9 or console9):
        return vm
    # Check the order in this build, not a hardcoded address or the first platform call.
    early = locate('_PE_init_platform')
    late = locate('_PE_init_platform', 2)
    path = [early, vm, locate('_serial_init'), locate('_PE_create_console'),
            locate('_PE_init_printf'), late, locate('_machine_startup')]
    need(early[1] == late[1] and all(a[0] < b[0] for a, b in zip(path, path[1:])),
         'unexpected platform call order')
    if console9:
        console, printf = path[3:5]
        need(list(symbols.values()).count('_PE_create_console') == 1 and
             console[0] + 8 == printf[0], 'unexpected console / printf layout')
        return console
    if serial9:
        serial = path[2]
        inherit = locate('_PE_consistent_debug_inherit')
        need(list(symbols.values()).count('_serial_init') == 1 and
             vm[0] < inherit[0] and inherit[0] + 4 == serial[0],
             'unexpected serial initialization order')
        return serial
    return late


def check_timing(original, result, pc, mmu, off, branch, restored, vm_api=None, *, pe12=False, serial9=False, console9=False):
    # The pinned script puts the third checkpoint at the first instruction
    # after the SCTLR read-back check, with its timer literal at byte 64.
    site, timer = mmu + 0x20, pc + 0x138
    first, delay = 0xd2a00600, 6
    if vm_api is not None:
        site, target = vm_call(vm_api, original, pe12=pe12, serial9=serial9, console9=console9)
        timer = pc + 0x198
        need(vm_api['CAVES'][4] - vm_api['ENTRY_VA'] == timer-pc, 'call checkpoint layout')
        call = branch(site, target) | 0x80000000
        need(struct.unpack_from('<I', original, off(site))[0] == call, 'original invocation')
        # The post-MMU path must still execute the original instruction.
        need(struct.unpack_from('<I', result, off(mmu+32))[0] == 0xd2a00600 and
             not any(result[off(pc+0x138):off(pc+0x138)+96]), 'earlier reset still present')
        first, delay = branch(timer, target) | 0x80000000, (12 if pe12 else 9)
    pos = off(timer)
    need(not any(original[pos:pos+96]), 'post-MMU slot in use')
    need(struct.unpack_from('<I', result, off(site))[0] == branch(site, timer),
         'post-MMU checkpoint not selected')
    code = struct.unpack_from('<16IQ', result, pos)
    need(code[0] == first and code[1] == code[5] == 0xd53be021
         and code[2] == 0x580001c2 and code[4] == 0xd5033fdf
         and code[16] == delay * 19200000, 'wrong post-MMU timer')
    need(code[3] == 0x8b020022 and code[6:8] == (0xeb02003f, 0x54ffffa3)
         and code[10:13] == (0xaa1f03e1, 0xaa1f03e2, 0xaa1f03e3), 'timer loop or reset arguments')
    need(code[8:10] == (0x52800120, 0x72b08000) and code[13] == 0xd4000003
         and code[14] == 0xd503205f and code[15] == 0x17ffffff,
         'unexpected PSCI reset sequence')
    restored[off(site):off(site)+4] = original[off(site):off(site)+4]
    restored[pos:pos+72] = original[pos:pos+72]
    if vm_api is not None:
        if console9:
            return dict(mode='post-console-9s', reset=True, reset_after='_PE_create_console',
                        reset_in='_arm_init', occurrence=1, call_va=hex(site), callee_va=hex(target),
                        reset_delay_seconds=9, assumed_counter_hz=19200000)
        if serial9:
            return dict(mode='post-serial-9s', reset=True, reset_after='_serial_init',
                        reset_in='_arm_init', occurrence=1, call_va=hex(site), callee_va=hex(target),
                        reset_delay_seconds=9, assumed_counter_hz=19200000)
        if pe12:
            return dict(mode='post-pe2-12s', reset=True, reset_after='_PE_init_platform',
                        reset_in='_arm_init', occurrence=2, call_va=hex(site), callee_va=hex(target),
                        reset_delay_seconds=12, assumed_counter_hz=19200000)
        return dict(mode='post-vm-9s', reset=True, reset_after='_arm_vm_init',
                    reset_in='_arm_init', occurrence=1, call_va=hex(site), callee_va=hex(target),
                    reset_delay_seconds=9, assumed_counter_hz=19200000)
    return dict(mode='post-mmu-6s', reset=True, after_mmu_va=hex(site),
                reset_delay_seconds=6, assumed_counter_hz=19200000)


def check(script, original, result, *, mmu6=False, vm9=False, pe12=False, serial9=False, console9=False):
    need(sum((mmu6, vm9, pe12, serial9, console9)) <= 1, 'one reset checkpoint')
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
    vm_api = runpy.run_path(str(script), run_name='vm_probe') if vm9 or pe12 or serial9 or console9 else None
    info = (check_timing(original, result, pc, mmu, off, branch, restored, vm_api, pe12=pe12, serial9=serial9, console9=console9)
            if mmu6 or vm9 or pe12 or serial9 or console9 else
            dict(mode='entry-colors-no-reset', reset=False))
    need(word(caves[1]+88) == 0xd5181000 and restored == original, 'unexpected kernel changes')
    return dict(**info, upstream_sha256=PIN,
                original_sha256=sha(original), diagnostic_sha256=sha(result),
                entry_va=hex(pc), before_mmu_va=hex(mmu))


def instrument(upstream, tmp, image, *, mmu6=False, vm9=False, pe12=False, serial9=False, console9=False):
    need(sum((mmu6, vm9, pe12, serial9, console9)) <= 1, 'one reset checkpoint')
    script = inspect_source(upstream)
    work = tmp/'diagnostic-copy.macho'
    with work.open('xb') as out:
        out.write(image)
    opts = ['--reset-delay', '6'] if mmu6 else ['--no-reset']
    if vm9:
        opts = ['--reset-delay', '9', '--reset-after', '_arm_vm_init', '--in', '_arm_init', '--occurrence', '1']
    if pe12:
        opts = ['--reset-delay', '12', '--reset-after', '_PE_init_platform', '--in', '_arm_init', '--occurrence', '2']
    if serial9:
        opts = ['--reset-delay', '9', '--reset-after', '_serial_init', '--in', '_arm_init', '--occurrence', '1']
    if console9:
        opts = ['--reset-delay', '9', '--reset-after', '_PE_create_console', '--in', '_arm_init', '--occurrence', '1']
    subprocess.run([sys.executable, str(script), str(work), *opts], check=True)
    result = work.read_bytes()
    evidence = check(script, image, result, mmu6=mmu6, vm9=vm9, pe12=pe12, serial9=serial9, console9=console9)
    label = evidence["mode"] if evidence["reset"] else "no-reset"
    print(f"::notice::20F66 entry probe {label}: original=" + evidence['original_sha256'] +
          " diagnostic=" + evidence['diagnostic_sha256'])
    return result, evidence
