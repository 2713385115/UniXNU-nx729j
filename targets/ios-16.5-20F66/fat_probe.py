"""Read back a trial FAT payload. No boot image, storage target or device commands."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tomllib

from verify import need, read_apple, check_generated

ARGS = ['-v', 'serial=0', 'cpus=1', 'qcom-usb-debug=1', 'native-ufs-root=1', 'pmgr=2', 'native-source-storage=1']
MIB = 64

# D221AP Erase / 20F66: unmodified StaticTrustCache then Cryptex1,SystemTrustCache.
# Independent serialized bundle pin, not an Image4 policy or authorization.
TRUST_BUNDLE_SHA256 = 'd29198a360894248df37b1aab9c470596903048c7333c732e7d7a7f251dbbd5c'


def check_trust_bundle(data):
    need(hashlib.sha256(data).hexdigest() == TRUST_BUNDLE_SHA256,
         '20F66 trust bundle differs from the reviewed D221AP inputs')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def validate(files, record, kernel, tree, trust, policies=None):
    need(set(files) == {'unixnu.toml', 'Payloads/kernel.macho', 'Payloads/kernel.macho.adt',
                        'Payloads/kernel.macho.trustcache', 'Payloads/kernel.macho.vroot'}, 'unexpected FAT contents')
    cfg = tomllib.loads(files['unixnu.toml'].decode())
    entries = cfg['entry']
    need(cfg['boot']['default'] == 'xnu' and [e['id'] for e in entries] == ['xnu','reset','shutdown'],
         'FAT boot entries')
    need(entries[0]['path'] == 'Payloads/kernel.macho' and entries[0]['type'] == 'xnu' and
         entries[0]['args'] == record['kernel_args'] == ' '.join(ARGS) and
         'initrd' not in entries[0], 'FAT boot parameters')
    need(files['Payloads/kernel.macho'] == kernel and
         record['payload_kernel_sha256'] == record['kernel_sha256'] == sha(kernel), 'FAT kernel')
    need(files['Payloads/kernel.macho.trustcache'] == trust and
         record['trust_cache_sha256'] == sha(trust), 'FAT trust bundle')
    need(record['data_ramdisk_sha256'] is None and record['gpu_addon_sha256'] is None and
         not any(record[k] for k in ['skip_setup', 'panic_screen', 'hardware_tested']), 'FAT extras')
    check_trust_bundle(files['Payloads/kernel.macho.trustcache'])
    need(policies is not None and len(policies) >= 32 and policies[:8] == b'VROOTB01', 'FAT root policies')
    need(files['Payloads/kernel.macho.vroot'] == policies, 'FAT root policy bundle')
    adt = files['Payloads/kernel.macho.adt']
    need(sha(adt) == record['adt_sha256'], 'FAT ADT digest')
    expected, actual = read_apple(tree), read_apple(adt)
    for decoded in (expected, actual):
        check_generated(decoded)
        seed=decoded['/device-tree/chosen'].pop('random-seed', b'')
        need(len(seed)==256 and any(seed), 'FAT seed')
    need(actual == expected, 'FAT ADT mismatch')
    need(actual['/device-tree/chosen/memory-map'].get('RootPolicies') == bytes(16), 'FAT RootPolicies placeholder')
    return adt


def prepare_payload(board,trust):
    check_trust_bundle(trust)
    spec=board['payload']
    need(spec.get('root_policies') == '{tree}/build/sheng-source-storage/root-policies.bin',
         'root policies handoff path mismatch')
    need(board['board']['os_profile']=='ios-16.5-20F66' and
         {k:v for k,v in spec.items() if k != 'root_policies'} == {'adt':{'chip_id':'207'},'trust_cache_sha256':[sha(trust)],'pmgr_symbol':''},
         '20F66 profile or trust cache pin mismatch')
    spec.update(size_mib=MIB, volume='NX729JTEST', loader='firmware',
                title='NX729J 20F66 host test', kernel_args=ARGS)


def build(ctx, tmp, kernel, tree, trust, *, identity):
    from unixnu import payload
    prepare_payload(ctx.board,trust)
    ctx.args.unique_chip_id = identity
    ctx.args.trust_cache = str(tmp/'original.trustcache')
    need(Path(ctx.args.trust_cache).read_bytes() == trust, 'trust input')
    payload.begin_build(ctx)
    fat = payload.build(ctx)
    payload.finish_build(ctx)
    payload.require_complete(ctx)
    record = json.loads(payload.paths(ctx)[2].read_bytes())
    need(record['payload_bytes'] == fat.stat().st_size == MIB << 20 and
         sha(fat.read_bytes()) == record['payload_sha256'], 'FAT image digest')
    out = tmp/'readback'
    out.mkdir()
    subprocess.run(['mcopy','-i',fat,'-s','::/EFI',out], check=True,
                   env=dict(os.environ, MTOOLS_SKIP_CHECK='1', TZ='UTC'))
    base = out/'EFI/UniXNU'
    files = {p.relative_to(base).as_posix(): p.read_bytes() for p in base.rglob('*') if p.is_file()}
    policy_spec = ctx.board['payload'].get('root_policies')
    need(bool(policy_spec), 'root policies not configured')
    policies = Path(policy_spec.format(tree=ctx.tree, out=ctx.work)).read_bytes()
    adt = validate(files, record, kernel, tree, trust, policies)
    print("::notice::45Q 20F66 FAT readback: chosen method matched (9 bytes); not boot tested")
    print(f"::notice::20F66 FAT readback: {fat.stat().st_size} bytes sha256={record['payload_sha256']}; "
          f"ADT={len(adt)}; unchanged kernel and trust; no Data, boot image or device")
    return adt
