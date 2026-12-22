"""20F66 metadata only: no restore, extraction, storage offsets or device access."""
import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import struct
import sys
from types import SimpleNamespace
import zipfile

from verify import CONFIG, Q, git, need, volume_manifest


def check_root(raw, digest):
    need(len(raw) == 229 and hashlib.sha384(raw).digest() == digest, 'root_hash digest')


def inspect_udif(read_at, size):
    """Follow unixnu.udif.Image; validate only the sector index, not the data."""
    from unixnu import udif as fmt
    tail = read_at(size-512, 512)
    need(len(tail) == 512 and tail[:4] == b'koly', 'UDIF trailer')
    need(struct.unpack_from('>II', tail, 4) == (4, 512), 'UDIF version')
    fork, length = struct.unpack_from('>QQ', tail, 0x18)
    off, count = struct.unpack_from('>QQ', tail, 0xd8)
    sectors, = struct.unpack_from('>Q', tail, 0x1ec)
    need(fork+length <= off and 0 < count <= 32 << 20 and off+count <= size-512,
         'UDIF metadata bounds')
    need(0 < sectors < 1 << 55, 'UDIF sector count')
    tables = plistlib.loads(read_at(off, count))['resource-fork']['blkx']
    rows = []
    for table in tables:
        data = table['Data']
        need(len(data) >= 204 and data[:4] == b'mish', 'UDIF table')
        first, = struct.unpack_from('>Q', data, 8)
        base, = struct.unpack_from('>Q', data, 24)
        n, = struct.unpack_from('>I', data, 200)
        need(204+40*n <= len(data), 'UDIF record count')
        for i in range(n):
            kind, _, sector, num, pos, stored = struct.unpack_from('>IIQQQQ', data, 204+40*i)
            if kind in (fmt.COMMENT, fmt.TERMINATOR):
                continue
            need(kind in (fmt.ZERO_FILL, fmt.IGNORE, fmt.RAW, fmt.ZLIB, fmt.BZIP2, fmt.LZFSE),
                 'unsupported UDIF chunk')
            if kind not in (fmt.ZERO_FILL, fmt.IGNORE):
                need(stored > 0 and base+pos+stored <= length, 'UDIF data bounds')
                need(kind != fmt.RAW or stored == num*512, 'UDIF raw length')
            rows.append((first+sector, num))
    cursor = 0
    for start, num in sorted(rows):
        need(start == cursor and num > 0, 'UDIF gap or overlap')
        cursor += num
    need(cursor == sectors, 'UDIF total')
    return dict(logical_bytes=sectors*512, tables=len(tables), chunks=len(rows))


def audit(source):
    raw = source.zip.read('BuildManifest.plist')
    need(hashlib.sha256(raw).hexdigest() == Q['build_manifest_sha256'], 'manifest digest')
    manifest = source.identity['Manifest']
    members = volume_manifest(manifest)['members']
    names = source.zip.namelist()
    for name in ['BuildManifest.plist', *members.values()]:
        need(names.count(name) == 1, 'missing or duplicate ZIP member')
    volumes = {}
    for key, root, method in [('OS', 'SystemVolume', zipfile.ZIP_STORED),
                              ('Cryptex1,SystemOS', 'Cryptex1,SystemVolume', zipfile.ZIP_DEFLATED)]:
        need(source.info(root)[1] == 229, 'root_hash size')
        check_root(source.read(root), manifest[root]['Digest'])
        name, size, packed = source.info(key)
        entry = source.zip.getinfo(name)
        need(not entry.flag_bits & 1 and entry.compress_type == method and size >= 512
             and packed > 0, 'unexpected ZIP format')
        result = dict(member=name, member_bytes=size, compressed_bytes=packed,
                      root_hash_sha384_matches=True, logical_bytes=None)
        if method == zipfile.ZIP_STORED:
            need(size == packed, 'stored size')
            with source.zip.open(entry):
                origin = source.stream.tell()

                def read_at(offset, n):
                    need(0 <= offset and offset+n <= size, 'member bounds')
                    source.stream.seek(origin+offset)
                    data = source.stream.read(n)
                    need(len(data) == n, 'truncated range')
                    return data

                result.update(inspect_udif(read_at, size))
        volumes[key] = result
    return dict(build='20F66', identity='iPhone10,6 / D221AP', volumes=volumes,
                manifest_sha256=Q['build_manifest_sha256'], verified_volume_contents=False,
                storage_configured=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--unixnu', type=Path, required=True)
    p.add_argument('--ipsw', type=Path, help='optional local copy of the same Apple restore archive')
    p.add_argument('--report', type=Path)
    args = p.parse_args()
    u = args.unixnu.resolve()
    need(git(u, 'rev-parse', 'HEAD').decode().strip() == Q['unixnu_revision'], 'upstream revision')
    sys.path.insert(0, str(u/'scripts'))
    from unixnu.ipsw import Ipsw
    source = Ipsw(SimpleNamespace(board=CONFIG, out_root=u/'out'),
                  spec=str(args.ipsw.resolve()) if args.ipsw else CONFIG['ipsw']['url'])
    try:
        result = audit(source)
    finally:
        source.zip.close()
        source.stream.close()
    report = json.dumps(result, indent=2)+'\n'
    if args.report:
        args.report.write_bytes(report.encode())
    print(report, end='')


if __name__ == '__main__':
    main()
