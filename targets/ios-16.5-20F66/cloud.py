"""Prepare and validate a native-only 20F66 compile in a disposable CI workspace."""
import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

from verify import CONFIG, HERE, Q, git, need, stage_probe, stage_cpu, check_native

OS = 'ios-16.5-20F66'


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
    need(set(selected) == set(pins)-{'SoftwareAES'}, 'unexpected component selection')
    for name, path in selected.items():
        need(path and git(path,'rev-parse','HEAD').decode().strip()==pins[name], name+' revision')
    report = json.loads((HERE/'qualification.json').read_bytes())
    cpu = selected['ArmCpu'].resolve()
    need(cpu == (board/'drivers/ArmCpu').resolve() and
         hashlib.sha256((cpu/'ArmCpu.cpp').read_bytes()).hexdigest() == report['armcpu_probe_sha256'],
         'ArmCpu probe override missing or changed')
    planned = [p.stem for p in patches.plan(ctx, modules)]
    need(planned == report['ordered_apply_only'], 'patch order differs from qualification')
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
    for name in ('NATIVE_UFS','NATIVE_ADRENO','OWNER_DATA_MOUNT','ARM64_16K_PAGES'):
        need(flags['XNU_'+name]=='0', name)
    check_native(ctx.board,flags)
    kernel.archive_plan(ctx)
    print('NX729J / SM8550 / iPhone10,6 / iOS 16.5 (20F66) / arm64 /',env['UNIXNU_XNU_TAG'])
    print('Native only;',len(planned),'platform patches. No IPSW, payload or boot image.')


def provider_define(native):
    """Inspect the clang -MJ record used to build libpthread, without logging argv."""
    recipe = native.parent/'osfmk/DEVELOPMENT/prng_random.o.json'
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
        if flag == '-UXNU_SOURCE_CORECRYPTO14':
            state = 'undefined'
        elif flag in ('-DXNU_SOURCE_CORECRYPTO14', '-DXNU_SOURCE_CORECRYPTO14=1'):
            state = 'enabled'
        elif flag.startswith('-DXNU_SOURCE_CORECRYPTO14='):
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
    need(provider_define(native)=='enabled','expected source provider define in prng_random.o')
    output = work/'kernel/kernel.macho'
    record = json.loads(output.with_suffix('.json').read_bytes())
    raw = output.read_bytes()
    need(record['mode']=='native-only' and record['prelink_skipped'] is True,'unexpected prelink')
    need(struct.unpack_from('<4I',raw)==(0xfeedfacf,0x100000c,0,2),'expected arm64 MH_EXECUTE')
    need(b'_source_corecrypto14_bootstrap\0' in raw,'missing source provider entry')
    digest = hashlib.sha256(raw).hexdigest()
    need(record['native_sha256']==digest==record['candidate_sha256'],'native digest')
    need(git(work/'tree/.cache/xnu-work','rev-parse','HEAD').decode().strip()==CONFIG['os']['xnu_revision'],'source drift')
    print('Native XNU only:',len(raw),'bytes; SHA-256:',digest)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('action',choices=['stage','check','output','diagnose'])
    p.add_argument('--unixnu',type=Path,required=True)
    p.add_argument('--board',type=Path,required=True)
    p.add_argument('--soc',type=Path)
    args = p.parse_args()
    u, board = args.unixnu.resolve(), args.board.resolve()
    need(git(u,'rev-parse','HEAD').decode().strip()==Q['unixnu_revision'],'UniXNU revision')
    if args.action == 'stage':
        stage_probe(u,board)
        stage_cpu(u,board)
    elif args.action == 'check':
        check_plan(u,board,args.soc)
    elif args.action == 'diagnose':
        report_failure(u)
    else:
        check_output(u)
