import hashlib
import struct
import sys
from pathlib import Path

# Apollo's OS-specific pool (a7efc0c), not its board, runtime or storage settings.
CACHE = 'e6fa75598f47b5a9460a60913e2ac8e4cd6cd60eb475bb31da65b68ffbcfdad5'
LIBM = 'com.apple.kec.Libm'
POOL = ('0000807f0000004100008040db0f493f', 1228,
        '73df5b757c53532583e3686b7d93df11ec1f5dd8c201d05502654a7812cc385f')


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def check_pool(blob, va):
    from emit_prelink import pc_relative_target
    start, end = 0x1054, 0x1520
    prefix, size, digest = POOL
    pool = blob[start:end]
    require(len(pool) == size and pool.startswith(bytes.fromhex(prefix))
            and hashlib.sha256(pool).hexdigest() == digest, '20F66 Libm identity')
    require(blob[start-4:start] == bytes.fromhex('c0035fd6') and
            blob[end:end+4] == bytes.fromhex('fd7bbfa9'), '20F66 Libm boundaries')
    refs = 0
    for offset in range(0, len(blob)-3, 4):
        if start <= offset < end:
            continue
        word, = struct.unpack_from('<I', blob, offset)
        target = pc_relative_target(word, va+offset)
        if not target or target[1] or not va+start <= target[0] < va+end:
            continue
        require(word & 0x9f000000 == 0x10000000 or word & 0x3b000000 == 0x18000000,
                'unexpected direct branch into Libm constants')
        refs += 1
    require(refs > 0, 'no data references to Libm constants')
    return dict(offset=start, size=size, sha256=digest, references=refs, direct_branches=0)


def inventory(raw, roots):
    from native_prelink import macho, backed_offset, unserialize_xml
    import emit_prelink as ep
    require(hashlib.sha256(raw).hexdigest() == CACHE, 'unexpected kernelcache')
    parent = macho(raw)['segments']
    info, = [s for s in parent if s['name'] == '__PRELINK_INFO']
    at = backed_offset(parent, info['va'], info['filesize'], len(raw))
    rows = unserialize_xml(raw[at:at+info['filesize']])['_PrelinkInfoDictionary']
    entries = {r['CFBundleIdentifier']:r for r in rows}
    require(len(entries) == len(rows) and len(set(roots)) == len(roots), 'duplicate component')
    pending, seen, interfaces, modules = list(roots), set(), [], {}
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        require(name in entries, 'missing component '+name)
        row = entries[name]
        if row.get('OSKernelResource') is True:
            interfaces.append(name)
            continue
        pending.extend(row.get('OSBundleLibraries') or {})
        if row.get('_PrelinkExecutableSize'):
            pos = backed_offset(parent, row['_PrelinkExecutableLoadAddr'], 32, len(raw))
            modules[name] = macho(raw, pos)
    require({LIBM,'com.apple.kec.corecrypto','com.apple.filesystems.apfs'} <= modules.keys(),
            'incomplete prelink selection')
    text, = [s for s in modules[LIBM]['segments'] if s['name'] == '__TEXT_EXEC']
    at = backed_offset(parent, text['va'], text['filesize'], len(raw))
    pool = check_pool(raw[at:at+text['filesize']], text['va'])
    prior = ep.MATH_LITERAL_POOLS
    try:
        ep.MATH_LITERAL_POOLS = prior + (POOL,)
        inv = ep.instruction_inventory(raw, parent, modules)
    finally:
        ep.MATH_LITERAL_POOLS = prior
    hits = [r for r in inv['known_inline_data'] if r['sha256'] == POOL[2]]
    require(hits == [dict(module=LIBM, va=text['va']+pool['offset'], size=POOL[1], sha256=POOL[2])],
            'Libm pool must match exactly once')
    return dict(roots=len(roots), components=sorted(modules), interfaces=sorted(interfaces),
                pool=pool, pc_relative=inv['pc_relative_encodings_preserved'])


if __name__ == '__main__':
    # Called by UniXNU in its disposable build tree; do not edit the shared kit.
    import argparse
    sys.path.insert(0, str(Path.cwd()/'kits/XnuPrelink'))
    import emit_prelink as emitter
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument('--prelinked', type=Path, required=True)
    parser.add_argument('--root', action='append', required=True)
    args, _ = parser.parse_known_args()
    inventory(args.prelinked.read_bytes(), args.root)
    emitter.MATH_LITERAL_POOLS += (POOL,)
    emitter.main()
