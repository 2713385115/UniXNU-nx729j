"""NX729J stage 3: logging-enabled payload probe. No device operations."""
import json
import os
from pathlib import Path
import struct
import subprocess
import tomllib
import zlib

import check_embedded
from empty_boot import DEVICE, DTB, SHIM, PAGE, LIMIT, PINS, Q, git, need, sha, seal
from fat_probe import ARGS, MIB

PREFIX = '[handoff-20f66] stage3 '
ENTRY_PREFIX = PREFIX + 'entry '
CONSOLE9_PREFIX = ENTRY_PREFIX + 'console9 '
CONSOLE9_IMAGE = 'NX729J-20F66-console9.img'
SERIAL9_PREFIX = ENTRY_PREFIX + 'serial9 '
SERIAL9_IMAGE = 'NX729J-20F66-serial9.img'
PE12_PREFIX = ENTRY_PREFIX + 'pe12 '
PE12_IMAGE = 'NX729J-20F66-pe12.img'
VM9_PREFIX = ENTRY_PREFIX + 'vm9 '
VM9_IMAGE = 'NX729J-20F66-vm9.img'
MMU6_PREFIX = ENTRY_PREFIX + 'mmu6 '
MMU6_IMAGE = 'NX729J-20F66-mmu6.img'
ENTRY_IMAGE = 'NX729J-20F66-entry.img'
SEALED = 'NX729J-20F66-stage3.sealed'
IMAGE = 'NX729J-20F66-stage3.img'
KERNEL = 'Payloads/kernel.macho'
FAT_BYTES = MIB << 20
CHUNK = 1 << 20
FD_SIZE = 3 << 20
CONFIG = b'''version = 1
[boot]
timeout = -1
default = "tools"
[ui]
title = "NX729J 20F66 - Stage 3"
[kits]
autoload = false
[[entry]]
id = "tools"
title = "Tools"
type = "action"
action = "tools"
[[entry]]
id = "xnu"
title = "XNU - iOS 16.5 (20F66)"
type = "xnu"
path = "Payloads/kernel.macho"
args = "-v serial=0 cpus=1 qcom-usb-debug=1 native-ufs-root=1 pmgr=2 native-source-storage=1"
confirm = "Start test kernel without a system volume?"
[[entry]]
id = "reset"
title = "Restart"
type = "action"
action = "reset"
[[entry]]
id = "shutdown"
title = "Power off"
type = "action"
action = "shutdown"
'''


ENTRY_CONFIG = CONFIG.replace(b'NX729J 20F66 - Stage 3', b'NX729J 20F66 - Entry probe')


MMU6_CONFIG = (ENTRY_CONFIG.replace(b'Entry probe', b'MMU reset 6s')
               .replace(b'Start test kernel without a system volume?',
                        b'Run diagnostic? Expect a reset about 6s after MMU enable.'))


VM9_CONFIG = (ENTRY_CONFIG.replace(b'Entry probe', b'VM init reset 9s')
              .replace(b'Start test kernel without a system volume?',
                       b'Run diagnostic? Expect reset 9s after arm_vm_init returns.'))


PE12_CONFIG = (ENTRY_CONFIG.replace(b'Entry probe', b'PE2 reset 12s')
               .replace(b'Start test kernel without a system volume?',
                        b'Run diagnostic? Reset 12s after second PE_init_platform returns.'))


SERIAL9_CONFIG = (ENTRY_CONFIG.replace(b'Entry probe', b'Serial reset 9s')
                  .replace(b'Start test kernel without a system volume?',
                           b'Run diagnostic? Reset 9s after serial_init returns.'))


CONSOLE9_CONFIG = (ENTRY_CONFIG.replace(b'Entry probe', b'Console DT 9s')
                   .replace(b'Start test kernel without a system volume?',
                            b'Run diagnostic? Reset 9s after PE_create_console returns.'))


def expected_files(kernel, adt, trust, *, entry=False, mmu6=False, vm9=False, pe12=False, serial9=False, console9=False, vroot=None):
    need(not console9 or (entry and not any((mmu6, vm9, pe12, serial9))), 'console9 requires a single entry probe')
    need(not serial9 or (entry and not any((mmu6, vm9, pe12))), 'serial9 requires a single entry probe')
    need(not pe12 or (entry and not mmu6 and not vm9), 'PE2 requires a single entry probe')
    need(not vm9 or (entry and not mmu6), 'select a single entry probe')
    need(not mmu6 or entry, 'MMU diagnostic requires entry markers')
    config = ENTRY_CONFIG if entry else CONFIG
    if mmu6 or vm9:
        config = VM9_CONFIG if vm9 else MMU6_CONFIG
    if pe12:
        config = PE12_CONFIG
    if serial9:
        config = SERIAL9_CONFIG
    if console9:
        config = CONSOLE9_CONFIG
    cfg = tomllib.loads(config.decode('ascii'))
    tools, xnu, reset, off = cfg['entry']
    need(cfg['boot'] == {'timeout': -1, 'default': 'tools'} and not cfg['kits']['autoload'],
         'stage3 default')
    for entry, action in [(tools, 'tools'), (reset, 'reset'), (off, 'shutdown')]:
        need(entry['type'] == 'action' and entry['id'] == entry['action'] == action, 'action')
    need(xnu['type'] == xnu['id'] == 'xnu' and xnu['args'] == ' '.join(ARGS)
         and xnu['path'] == KERNEL and xnu['confirm'] and 'initrd' not in xnu, 'xnu menu')
    files = {'unixnu.toml': config, KERNEL: kernel, KERNEL+'.adt': adt, KERNEL+'.trustcache': trust}
    if vroot is not None:
        need(len(vroot) >= 32 and vroot[:8] == b'VROOTB01', 'stage3 root policy bundle')
        files[KERNEL+'.vroot'] = vroot
    return files


def check_chunks(packed):
    need(24 <= len(packed) <= LIMIT and len(packed) % PAGE == 0, 'mailbox length')
    need(struct.unpack_from('<8sQII', packed) == (b'UNXNFAT1', FAT_BYTES, CHUNK, MIB),
         'FAT geometry')
    pos = 24 + MIB*8
    for i in range(MIB):
        offset, n = struct.unpack_from('<II', packed, 24 + i*8)
        end = offset+n
        need(offset == pos and n > 8 and end <= len(packed), 'chunk bounds')
        need(struct.unpack_from('<II', packed, offset) == (n-8, CHUNK), 'EFI block lengths')
        pos = (end+7) & ~7
        need(not any(packed[end:pos]), 'chunk padding')
    need(((end+PAGE-1) & ~(PAGE-1)) == len(packed) and not any(packed[end:]), 'mailbox end')


def unpack(image, record):
    need(2*PAGE < len(image) <= LIMIT and image[:8] == b'ANDROID!', 'v4 size/magic')
    length, ram, osver, header = struct.unpack_from('<4I', image, 8)
    version, = struct.unpack_from('<I', image, 40)
    sig, = struct.unpack_from('<I', image, 1580)
    end = PAGE+length
    need((ram, osver, header, version, sig) == (0, 0, 1584, 4, PAGE) and length > 0
         and len(image) == ((end+PAGE-1)//PAGE+1)*PAGE, 'boot header')
    need(not any(image[24:40]+image[44:1580]+image[1584:PAGE]+image[end:]), 'padding')
    body = image[PAGE:end]
    dec = zlib.decompressobj(31)
    raw = dec.decompress(body, LIMIT+1)
    need(dec.eof and len(raw) <= LIMIT and sha(dec.unused_data) == PINS['firmware_dtb_sha256'],
         'firmware DTB or gzip')
    s = record['shim_bytes']
    need(64 <= s < 65536 and s % 16 == 0 and len(raw) > s+FD_SIZE
         and raw[56:60] == b'ARM\x64'
         and struct.unpack_from('<QQ', raw, 8) == (0xA7100000,len(raw)), 'full ARM64 span')
    fd, packed = raw[s:s+FD_SIZE], raw[s+FD_SIZE:]
    check_chunks(packed)
    expected = dict(image_sha256=sha(image), image_bytes=len(image), header_version=4,
                    kernel_sha256=sha(body), fd_sha256=sha(fd), selected_fd_sha256=sha(fd),
                    dtb_sha256=sha(dec.unused_data), ramdisk_encoding='uefi-chunks',
                    ramdisk_bytes=0, ramdisk_decoded_bytes=FAT_BYTES, hardware_tested=False)
    for key, value in expected.items():
        need(record.get(key) == value, 'boot record: '+key)
    check_embedded.inspect(fd, record['separate_fvmain_sha256'], logger=True)
    return packed


def readback(decoded, tmp, expected):
    root = tmp/'decoded'
    root.mkdir()
    subprocess.run(['mcopy', '-i', decoded, '-s', '::/EFI', root], check=True,
                   env=dict(os.environ, MTOOLS_SKIP_CHECK='1', TZ='UTC'))
    actual = {p.relative_to(root).as_posix(): p.read_bytes()
              for p in root.rglob('*') if p.is_file()}
    need(actual == {'EFI/UniXNU/'+k:v for k,v in expected.items()}, 'final FAT contents')


def export(ctx, fw, tmp, kernel, adt, trust, *, diagnostic=None):
    from unixnu import bootimg, payload, ramdisk
    need(os.getenv('GITHUB_ACTIONS') == 'true' and os.environ['GITHUB_RUN_ATTEMPT'] == '1',
         'first run only')
    revision = git(DEVICE,'rev-parse','HEAD').decode().strip()
    subject = git(DEVICE,'log','-1','--format=%s').decode().strip()
    mmu6 = diagnostic is not None and diagnostic['mode'] == 'post-mmu-6s'
    vm9 = diagnostic is not None and diagnostic['mode'] == 'post-vm-9s'
    prefix = ENTRY_PREFIX if diagnostic is not None else PREFIX
    if mmu6 or vm9:
        prefix = VM9_PREFIX if vm9 else MMU6_PREFIX
    pe12 = diagnostic is not None and diagnostic['mode'] == 'post-pe2-12s'
    if pe12:
        prefix = PE12_PREFIX
    serial9 = diagnostic is not None and diagnostic['mode'] == 'post-serial-9s'
    if serial9:
        prefix = SERIAL9_PREFIX
    console9 = diagnostic is not None and diagnostic['mode'] == 'post-console-9s'
    if console9:
        prefix = CONSOLE9_PREFIX
    need(revision == os.environ['GITHUB_SHA'] and subject.startswith(prefix)
         and len(subject) == len(prefix)+64, 'not requested')
    need(git(fw,'rev-parse','HEAD').decode().strip() == PINS['uefi'], 'firmware version')
    for name in [SHIM, DTB, 'Resources/Configs/nx729j.toml', 'Resources/Scripts/mkbootimg.py']:
        need((fw/name).read_bytes() == git(fw,'show','HEAD:'+name), 'original '+name)
    need(b'0x315441464E584E55' in (fw/SHIM).read_bytes(), 'need full payload shim')
    need(ctx.board['bootimg']['image'] == dict(header_version=4, embed_ramdisk_in_kernel=True,
         ramdisk_compression='uefi-chunks'), 'unexpected boot transport')
    policy_spec = ctx.board['payload'].get('root_policies')
    need(bool(policy_spec), 'stage3 root policies not configured')
    policies = Path(policy_spec.format(tree=ctx.tree, out=ctx.work)).read_bytes()
    files = expected_files(kernel, adt, trust, entry=diagnostic is not None, mmu6=mmu6, vm9=vm9, pe12=pe12, serial9=serial9, console9=console9, vroot=policies)
    stage = tmp/'stage3'
    for name, data in files.items():
        f = stage/'EFI/UniXNU'/name
        f.parent.mkdir(parents=True,exist_ok=True)
        f.write_bytes(data)
    fat = tmp/'stage3.fat'
    payload.write_volume(stage, fat, 'NX729JTEST', MIB)
    fv = fw/'Build/nx729jPkg/DEBUG_CLANGPDB/FV'
    out = tmp/IMAGE
    bootimg.build(ctx, fw, fv/'SILICIUM_UEFI.fd', fw/DTB, fat, out)
    record = json.loads((tmp/'boot.json').read_bytes())
    record.update(device='NX729J', os='ios-16.5-20F66', stage=3, xnu_included=True,
                  unixnu_revision=Q['unixnu_revision'], uefi_revision=PINS['uefi'],
                  separate_fvmain_sha256=sha((fv/'FVMAIN.Fv').read_bytes()),
                  root_volume=False, data_volume=False, signature_placeholder=True,
                  menu_default='tools', file_sha256={k:sha(v) for k,v in files.items()})
    if diagnostic is not None:
        need(diagnostic['diagnostic_sha256'] == sha(kernel) and diagnostic['reset'] is (mmu6 or vm9 or pe12 or serial9 or console9)
             and (not console9 or (diagnostic['reset_delay_seconds'] == 9 and
                                   diagnostic['reset_after'] == '_PE_create_console' and
                                   diagnostic['reset_in'] == '_arm_init' and diagnostic['occurrence'] == 1))
             and (not serial9 or (diagnostic['reset_delay_seconds'] == 9 and
                                  diagnostic['reset_after'] == '_serial_init' and
                                  diagnostic['reset_in'] == '_arm_init' and diagnostic['occurrence'] == 1))
             and (not pe12 or (diagnostic['reset_delay_seconds'] == 12 and
                               diagnostic['reset_after'] == '_PE_init_platform' and
                               diagnostic['reset_in'] == '_arm_init' and diagnostic['occurrence'] == 2))
             and (not vm9 or (diagnostic['reset_delay_seconds'] == 9 and
                              diagnostic['reset_after'] == '_arm_vm_init' and
                              diagnostic['reset_in'] == '_arm_init' and diagnostic['occurrence'] == 1))
             and (not mmu6 or diagnostic['reset_delay_seconds'] == 6),
             'probe metadata')
        record.update(entry_probe=diagnostic)
    image = out.read_bytes()
    packed = unpack(image, record)
    encoded, decoded = tmp/'encoded.bin', tmp/'decoded.fat'
    encoded.write_bytes(packed)
    ramdisk.decode(encoded, decoded, fw, ctx.tree)
    need(decoded.stat().st_size == FAT_BYTES and decoded.read_bytes() == fat.read_bytes(),
         'full FAT round trip')
    readback(decoded,tmp,files)
    record.update(fat_sha256=sha(decoded.read_bytes()), packed_sha256=sha(packed),
                  packed_bytes=len(packed), fat_checked=True)
    ciphertext = seal(image, json.dumps(record).encode(), subject[len(prefix):], revision,
                      os.environ['GITHUB_RUN_ID'])
    with Path(SEALED).open('xb') as f:
        f.write(ciphertext)
    print(f"::notice::NX729J stage3 sealed: bytes={len(image)} sha256={sha(image)} "
          f"fat={record['fat_sha256']} packed={len(packed)}; Tools default; not boot tested")
