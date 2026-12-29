"""Prepare and validate a non-bootable 20F66 static prelink in a disposable CI workspace."""
import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

from verify import CONFIG, HERE, Q, git, need, stage_probe, stage_cpu, check_native

OS = 'ios-16.5-20F66'


def install_20f66_generator(u):
    # Only touch the pinned disposable checkout used by the device CI stage.
    import hashlib
    path = u/'scripts/unixnu/devicetree.py'
    need(not path.is_symlink() and path.resolve().is_relative_to(u.resolve()), 'generator path')
    src = path.read_text(encoding='utf8')
    digest = lambda s: hashlib.sha256(s.encode()).hexdigest()
    if digest(src) == 'cdddda2890e4b8ef53b5fb0c5a92446dbfe5844f0527edfcdd92a3969942f144':
        return
    need(digest(src) == '7dff66a152ee856d02b68e0cfc72638d9ff9f591006c84c700d34bb71ac7674d', 'unreviewed UniXNU ADT generator')
    patched = src.replace("    children = [node('chosen', chosen, [node('memory-map', mappings), node('manifest-properties'), *chosen_children])]\n", "    if 'manifest-properties' not in chosen_table:\n        chosen_children.insert(0, node('manifest-properties'))\n    children = [node('chosen', chosen, [node('memory-map', mappings), *chosen_children])]\n")
    need(digest(patched) == 'cdddda2890e4b8ef53b5fb0c5a92446dbfe5844f0527edfcdd92a3969942f144', '20F66 generator patch failed')
    tmp = path.with_suffix('.r7n.tmp')
    with tmp.open('x', encoding='utf8', newline='\n') as f:
        f.write(patched)
    tmp.replace(path)


def check_plan(u, board, soc):
    sys.path.insert(0, str(u / 'scripts'))
    from unixnu import cli, feeds, kernel, patches
    options = ['build', 'kernel', '--skip-prelink', '-D', str(board), '--os', OS]
    if soc:
        options += ['--local-module', 'soc:sm8550=' + str(soc.resolve())]
    ctx = cli.Context(cli.parser().parse_args(options))
    modules = feeds.resolve(ctx)
    pins = json.loads((HERE.parents[1] / 'docs/pins.json').read_bytes())['modules']
    selected = {s['id']: modules[s['kind'],s['id']].path for s in ctx.component_specs}
    selected['sm8550'] = ctx.soc.path
    extra = set(selected) - (set(pins) - {'SoftwareAES'})
    missing = (set(pins) - {'SoftwareAES'}) - set(selected)
    print('R7U component selection extra:', sorted(extra), 'missing:', sorted(missing), flush=True)
    for name, path in selected.items():
        if name not in pins:
            continue
        need(path and git(path,'rev-parse','HEAD').decode().strip()==pins[name], name+' revision')
    report = json.loads((HERE/'qualification.json').read_bytes())
    cpu = selected['ArmCpu'].resolve()
    need(cpu == (board/'drivers/ArmCpu').resolve() and
         hashlib.sha256((cpu/'ArmCpu.cpp').read_bytes()).hexdigest() == report['armcpu_probe_sha256'],
         'ArmCpu probe override missing or changed')
    planned = [p.stem for p in patches.plan(ctx, modules)]
    qualified = report['ordered_apply_only']
    extra_patches = [p for p in planned if p not in set(qualified)]
    missing_patches = [p for p in qualified if p not in set(planned)]
    print('R7U planned patch diff extra:', extra_patches, 'missing:', missing_patches, flush=True)
    need(extra_patches == ['native-ufs-personality-8796', 'native-source-storage-runtime-8796'] and missing_patches == [] and [p for p in planned if p not in set(extra_patches)] == qualified, 'patch order differs from qualification')
    need(ctx.board['ipsw'] == CONFIG['ipsw'] and ctx.board['board']['os_profile']==OS, 'OS profile')
    need(ctx.board['ipsw']['product']=='iPhone10,6' and ctx.board['ipsw']['build']=='20F66','wrong identity')
    need(ctx.board['board']['name']=='nx729j' and ctx.board['soc']['name']=='sm8550','board')
    env = kernel.version_env(modules, ctx)
    for name, value in report['profile']['source_environment'].items():
        need(env['UNIXNU_'+name] == value, name+' differs from qualification')
    need(feeds.pinned_revision(ctx, modules['refer','xnu'], feeds.lock_read(ctx)) ==
         CONFIG['os']['xnu_revision'], 'unexpected XNU feed pin')
    flags = kernel.xnu_env(ctx)
    for name in ('ARMCPU','ARM_DT_PLATFORM','NATIVE_ARCH_TIMER'):
        need(flags['XNU_'+name]=='1', name)
    need(flags['XNU_NATIVE_UFS']=='1', 'NATIVE_UFS')
    for name in ('NATIVE_ADRENO','OWNER_DATA_MOUNT','ARM64_16K_PAGES'):
        need(flags['XNU_'+name]=='0', name)
    check_native(ctx.board,flags)
    kernel.archive_plan(ctx)
    print('NX729J / SM8550 / iPhone10,6 / iOS 16.5 (20F66) / arm64 /',env['UNIXNU_XNU_TAG'])
    need((board/'package/prelink20.py').read_bytes()==(HERE/'prelink20.py').read_bytes(),'prelink tool drift')
    need(selected['XnuPrelink'].resolve()==(u/'kits/XnuPrelink').resolve(),'unexpected prelink kit')
    print('Static prelink;',len(planned),'patches. No payload or boot image.')


def provider_define(native):
    return compile_define(native.parent/'osfmk/DEVELOPMENT/prng_random.o.json', 'XNU_SOURCE_CORECRYPTO14')


def compile_define(recipe, name):
    # Only expose the effective state of a requested define, not the full command.
    if not recipe.is_file():
        return 'no-record'
    try:
        args = json.loads(recipe.read_text().strip().rstrip(','))['arguments']
        if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
            return 'invalid-record'
    except (ValueError, KeyError, TypeError, OSError):
        return 'invalid-record'
    state = 'absent'
    it = iter(args)
    for flag in it:
        if flag in ('-D', '-U'):
            flag += next(it, '')
        if flag == '-U'+name:
            state = 'undefined'
        elif flag in ('-D'+name, '-D'+name+'=1'):
            state = 'enabled'
        elif flag.startswith('-D'+name+'='):
            state = 'other'
    return state


def report_failure(u):
    """Only fixed diagnostic labels, file sizes and digests leave the runner."""
    work = u/'out/nx729j'/OS/'nx729j'
    native = work/'tree'/CONFIG['kernel']['prelink']['kernel']
    candidate = work/'kernel/kernel.macho'
    log = work/'logs/kernel.log'
    status = ['prng_define=' + provider_define(native), 'kernel.log=' + str(log.is_file()), 'candidate=' + str(candidate.is_file()),
              'record=' + str(candidate.with_suffix('.json').is_file())]
    if native.is_file():
        raw = native.read_bytes()
        status.extend(['unstripped_bytes=' + str(len(raw)), 'sha256=' + hashlib.sha256(raw).hexdigest(),
                       'provider_symbol=' + str(b'_source_corecrypto14_bootstrap\0' in raw)])
    else:
        status.append('unstripped=absent')
    print('::error::20F66 checkpoints: ' + ' '.join(status))
    if log.is_file():
        with log.open('rb') as stream:
            stream.seek(max(0,log.stat().st_size-65536))
            tail = stream.read().decode(errors='replace')
        for label in ('Input does not contain the explicit source-provider bootstrap',
                      'Missing real provider code or POST HMAC field',
                      'Expected exactly one 32-byte POST HMAC field',
                      'Runtime header-relative text mapping differs from the POST file-offset contract',
                      'HMAC field must be outside the hashed instructions',
                      'Source kernel POST integrity field populated',
                      'No space left on device', 'Traceback (most recent call last)'):
            if label in tail:
                print('::error::kernel.log: ' + label)


def check_output(u):
    work = u/'out/nx729j'/OS/'nx729j'
    native = work/'tree'/CONFIG['kernel']['prelink']['kernel']
    need(provider_define(native)=='undefined','expected original provider selection in prng_random.o')
    pe_record = native.parent/'pexpert/DEVELOPMENT/pe_init.o.json'
    state = compile_define(pe_record, 'XNU_DT_PANIC_REGION')
    need(state == 'enabled', 'pe_init.o DT panic setting: '+state)
    print('::notice::NX729J pe_init.o XNU_DT_PANIC_REGION=1 verified')
    output = work/'kernel/kernel.macho'
    record = json.loads(output.with_suffix('.json').read_bytes())
    raw = output.read_bytes()
    for mark in (b'NX729J R7B ADT stage=', b'NX729J 538R5 TC ', b'NX729J 538R5 DT ', b'NX729J 538R5 REG img4 stored', b'NX729J 538R5 REG amfi stored'):
        need(mark in raw, 'missing R5 diagnostic marker: ' + repr(mark))
    need(record['mode']=='native-only' and record['prelink_skipped'] is True,'unexpected prelink')
    need(struct.unpack_from('<4I',raw)==(0xfeedfacf,0x100000c,0,2),'expected arm64 MH_EXECUTE')
    need(b'_source_corecrypto14_bootstrap\0' not in raw,'duplicate provider startup')
    need(b'embedded-panic-log-size\0' in raw and b'pram\0' in raw,
         'missing panic region property lookup in native kernel')
    need(b'_kalloc_sparse_prelink_index_version\0' in raw,'missing sparse prelink index')
    digest = hashlib.sha256(raw).hexdigest()
    need(record['native_sha256']==digest==record['candidate_sha256'],'native digest')
    need(git(work/'tree/.cache/xnu-work','rev-parse','HEAD').decode().strip()==CONFIG['os']['xnu_revision'],'source drift')
    need(compile_define(pe_record.with_name('pe_kprintf.o.json'),'XNU_QCOM_USB_DEBUG')=='enabled',
         'USB log hook not compiled')
    for token in (b'NX729J USB 45G START', b'NX729J 45G INIT ENTER', b'NX729J 45G INIT INACTIVE',
                  b'NX729J 45G USB stage=', b'45G wait=', b'NX729J 45G KEXT ', b'NX729J PANIC: ',b'QCOM PANIC END',b'qcom-usb-debug',
                  b'_qcom_usb_debug_init\0',b'_qcom_usb_debug_panic_drain\0'):
        need(token in raw, 'missing USB log link evidence: '+repr(token))
    for marker in (b'mac.begin', b'mac.end', b'security.request %s',
                   b'bsd.begin', b'iobsd.begin', b'iobsd.end'):
        need(b'NX729J 45H PROBE ' + marker in raw, 'missing 45H probe: ' + repr(marker))
    need(b'NX729J 45I REG enter\n' in raw, 'missing 45I registration entry')
    for rc in (b'0', b'-1'):
        need(b'NX729J 45I REG supplied=%d ready=%d rc='+rc+b'\n' in raw, 'missing 45I registration log')
    need(b'NX729J 45J REG %c calls=%u ready=%d set=%d same=%d\n' in raw, 'missing 45J lifetime marker')
    need(b'NX729J 45K PHASE=' in raw and b'NX729J 45K SCREEN ACTIVE' in raw, 'missing 45K screen markers')
    need(b'NX729J 45R CND  MAC=' in raw and b'  PANIC=' in raw, 'missing 45R snapshot markers')
    need(b'NX729J 45O DT n=%d q=%d p=%d len=%u eq=%d\n' in raw, 'missing 45O observer')
    need(b'NX729J 538 ADT queried=%d policy_rc=%d policy_len=%u manifest_rc=%d manifest_len=%u\n' in raw, 'missing 538 chosen observer')
    print('::notice::NX729J 45O ADT observer + 45K screen + 45J lifetime + 45I registration + 45H order + 45G USB markers; hardware unverified')
    print('Native XNU only:',len(raw),'bytes; SHA-256:',digest)


def prepare_cache(u):
    from types import SimpleNamespace
    sys.path.insert(0, str(u/'scripts'))
    from unixnu import ipsw
    # Official range reader; no provisioned device or credential is involved.
    ctx = SimpleNamespace(board=CONFIG, out_root=u/'out')
    source = ipsw.Ipsw(ctx, spec=CONFIG['ipsw']['url'])
    try:
        manifest = source.zip.read('BuildManifest.plist')
        need(hashlib.sha256(manifest).hexdigest()==Q['build_manifest_sha256'],'BuildManifest digest')
        need(source.member('KernelCache')==Q['kernel_member'],'wrong kernelcache member')
        cache = ipsw.kernelcache(ctx,source)
        need(cache==u/'out/ipsw/20F66/kernelcache.decompressed','cache path')
        need(hashlib.sha256(cache.read_bytes()).hexdigest()==CONFIG['kernel']['prelink']['kernelcache_sha256'],
             '20F66 cache digest')
    finally:
        source.zip.close()
        source.stream.close()
    print('20F66 D221AP BuildManifest and decompressed kernelcache verified')


def check_prelink(u):
    from prelink20 import POOL, LIBM
    work = u/'out/nx729j'/OS/'nx729j'
    native = work/'tree'/CONFIG['kernel']['prelink']['kernel']
    output = work/'kernel/kernel.macho'
    record = json.loads(output.with_suffix('.json').read_bytes())
    inv = json.loads((HERE/'qualification.json').read_bytes())['prelink_inventory']
    raw = output.read_bytes()
    for mark in (b'NX729J R7B ADT stage=', b'NX729J 538R5 TC ', b'NX729J 538R5 DT ', b'NX729J 538R5 REG img4 stored', b'NX729J 538R5 REG amfi stored'):
        need(mark in raw, 'missing R5 diagnostic marker: ' + repr(mark))
    need(struct.unpack_from('<4I',raw)==(0xfeedfacf,0x100000c,0,2),'candidate format')
    digest = hashlib.sha256(raw).hexdigest()
    need(record['candidate_sha256']==digest and record['candidate_bytes']==len(raw),'candidate digest')
    need(record['native_sha256']==hashlib.sha256(native.read_bytes()).hexdigest()!=digest,'native digest')
    need(record['original_sha256']==CONFIG['kernel']['prelink']['kernelcache_sha256'],'cache identity')
    need(record['page_size']==4096 and record['slide']==-0x1000000,'target layout')
    need(record['components']==inv['components'] and record['kernel_interfaces']==inv['interfaces'] and
         not record['codeless_components'],'component closure')
    need(record['pc_relative_encodings_preserved']==inv['pc_relative'] and
         sum(r['sha256']==POOL[2] and r['module']==LIBM for r in record['known_inline_data'])==1,
         'prelink instruction inventory')
    need(set(record['original_executable_sha256'])==set(inv['components']),'component executable coverage')
    need(all(record[key] is False for key in ('source_inputs_modified','runtime_qualified','abi_qualified','loadable')),
         'unexpected qualification')
    print(f"::notice::20F66 static only: {len(raw)} bytes; sha256={digest}; "
          f"{len(inv['components'])} modules; {inv['pc_relative']} PC-relative encodings; not runtime qualified")


def diagnose_prelink(u):
    import re
    log = u/'out/nx729j'/OS/'nx729j/logs/prelink.log'
    if not log.is_file():
        print('::error::Prelink log missing; check input preparation')
        return
    for line in reversed(log.read_text(errors='replace').splitlines()):
        if re.match(r'^(ValueError|KeyError|TypeError|AssertionError|ModuleNotFoundError|IndexError|struct.error): ',line):
            if not re.search(r'(?i)secret|token|password|credential|https?://|authorization|[/\\]',line):
                print('::error::prelink: '+line[:440].replace('%','%25').replace('::',': :'))
                return
    print('::error::Static prelink failed; no publishable exception')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('action',choices=['stage','check','output','diagnose','cache','prelink','prelink-failure'])
    p.add_argument('--unixnu',type=Path,required=True)
    p.add_argument('--board',type=Path,required=True)
    p.add_argument('--soc',type=Path)
    args = p.parse_args()
    u, board = args.unixnu.resolve(), args.board.resolve()
    need(git(u,'rev-parse','HEAD').decode().strip()==Q['unixnu_revision'],'UniXNU revision')
    if args.action == 'stage':
        stage_probe(u,board)
        install_20f66_generator(u)
        stage_cpu(u,board)
    elif args.action == 'check':
        check_plan(u,board,args.soc)
    elif args.action == 'cache':
        try:
            prepare_cache(u)
        except Exception as exc:
            # Keep transport paths, query strings and raw replies out of annotations.
            code = getattr(exc, 'code', None)
            print('::error::20F66 cache: '+type(exc).__name__+(f' HTTP {code}' if isinstance(code,int) else ''))
            raise
    elif args.action == 'prelink':
        try:
            check_prelink(u)
        except (ValueError,KeyError) as exc:
            if type(exc) is ValueError and str(exc).replace(' ','').isalpha():
                print('::error::20F66 candidate: '+str(exc)[:120])
            raise
    elif args.action == 'prelink-failure':
        diagnose_prelink(u)
    elif args.action == 'diagnose':
        report_failure(u)
    else:
        try:
            check_output(u)
        except ValueError as exc:
            if type(exc) is ValueError and str(exc).replace(' ','').isalpha():
                print('::error::20F66 native: '+str(exc)[:120])
            raise
