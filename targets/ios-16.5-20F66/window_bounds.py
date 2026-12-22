"""Host-only bounds for the default, contiguous DarwinBoot allocation on NX729J."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

from verify import HERE, git, need

DEVICE = HERE.parents[1]
MEM = 'Platforms/ZTE/nx729jPkg/Library/MemoryMapLib/MemoryMapLib.c'
BLOCK = 32 << 20
WINDOW = 256 << 20


def patched_map(fw, pins):
    need(git(fw, 'rev-parse', 'HEAD').decode().strip() == pins['uefi'], 'UEFI revision')
    patch = DEVICE/'patches/uefi/0001-nx729j-unixnu.patch'
    need(hashlib.sha256(patch.read_bytes()).hexdigest() == pins['firmware_patch_sha256'],
         'firmware patch drift')
    with tempfile.TemporaryDirectory() as folder:
        dst = Path(folder)/MEM
        dst.parent.mkdir(parents=True)
        dst.write_bytes(git(fw, 'show', 'HEAD:'+MEM).replace(b'\r\n', b'\n'))
        subprocess.run(['git', 'apply', '--no-index', '--include='+MEM, patch],
                       cwd=folder, check=True)
        data = dst.read_bytes().replace(b'\r\n', b'\n')
    need(hashlib.sha256(data).hexdigest() == pins['firmware_after_patch_lf'][MEM],
         'MemoryMapLib digest')
    return data.decode()


def runs(ranges):
    """Unlike total RAM, only physically adjacent free descriptors can be joined."""
    result = []
    for start, end in sorted(ranges):
        need(0 <= start < end <= 1 << 64 and not (start | end) & 4095, 'descriptor bounds')
        if result:
            need(start >= result[-1][1], 'overlap')
            if start == result[-1][1]:
                result[-1] = result[-1][0], end
                continue
        result.append((start, end))
    return result


def capacity(free, kernel_base):
    # DarwinBoot AllocateWindow, not AllocateSpan, without calling AllocatePages.
    residue = kernel_base % BLOCK
    return max([0] + [end - ((start+BLOCK-1)//BLOCK*BLOCK + residue)
                      for start, end in runs(free)])


def analyze(src):
    free, reserved, rows = [], [], []
    for line in src.splitlines():
        if not line.strip().startswith('{"'):
            continue
        name, x, size, hob, resource, _, mem, _ = [
            field.strip(' "') for field in line.strip().strip(',{}').split(',')]
        base = int(x, 0)
        if not 0x80000000 <= base < 0x100000000:
            continue
        end = base + int(size, 0)
        need(end <= 0x100000000, 'low DDR boundary')
        rows.append((base, end))
        if name == 'Kernel':
            reserved.append((mem, end-base))
        if hob == 'AddMem' and resource == 'SYS_MEM' and mem == 'Conv':
            free.append((base, end))
    runs(rows)
    need(reserved == [('Reserv', WINDOW)], 'Kernel reservation changed')
    need(len(free) == 2, 'unexpected static descriptor count')
    # Residue zero gives the most optimistic bound without a same-run Mach-O base.
    best = capacity(free, 0)
    return dict(scope='static low DDR only; not GetMemoryMap or AllocatePages',
                default_window_bytes=WINDOW, block_alignment_bytes=BLOCK,
                kernel_region_reserved=True,
                explicit_conventional_bytes=sorted(b-a for a, b in free),
                largest_contiguous_bytes=max(b-a for a, b in runs(free)),
                best_case_aligned_bytes=best, static_only_fits=best >= WINDOW,
                runtime_map_observed=False, runtime_allocation_verified=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--unixnu', type=Path, required=True)
    p.add_argument('--uefi', type=Path, required=True)
    p.add_argument('--report', type=Path)
    args = p.parse_args()
    pins = json.loads((DEVICE/'docs/pins.json').read_bytes())
    driver = args.unixnu/'drivers/DarwinBoot'
    need(git(driver, 'rev-parse', 'HEAD').decode().strip() == pins['modules']['DarwinBoot'],
         'DarwinBoot revision')
    src = git(driver, 'show', 'HEAD:DarwinBootPkg/Driver/DarwinBoot.c').decode()
    for token in ['#define WINDOW_SIZE  SIZE_256MB', '#define BLOCK_SIZE   SIZE_32MB',
                  'Candidate = ALIGN_VALUE (Descriptor->PhysicalStart, BLOCK_SIZE) + (Kernel->Base & (BLOCK_SIZE - 1))',
                  'Descriptor->Type != EfiConventionalMemory']:
        need(token in src, 'DarwinBoot allocation contract changed')
    result = analyze(patched_map(args.uefi, pins))
    report = json.dumps(result, indent=2)+'\n'
    if args.report:
        args.report.write_bytes(report.encode())
    print(report, end='')


if __name__ == '__main__':
    main()
