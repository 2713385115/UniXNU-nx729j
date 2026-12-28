"""Seal a native-only R128 kernel; open with the local owner key on stdin."""
import base64, hashlib, json, re, struct, sys
from pathlib import Path
from nacl.public import PrivateKey, PublicKey, SealedBox

PUBLIC = bytes.fromhex("80e4f958be68f99b43247e1c18b2765900e4a663aa91d83f6be124c5a5fe4443")

def metadata(raw, rev, run):
    if not re.fullmatch('[0-9a-f]{40}', rev) or not run.isdecimal():
        raise ValueError('invalid build identity')
    if struct.unpack_from('<4I',raw) != (0xfeedfacf,0x100000c,0,2):
        raise ValueError('expected ARM64 executable')
    return dict(target='nx729j-20F66-native',revision=rev,run=run,
                sha256=hashlib.sha256(raw).hexdigest(),size=len(raw))

def main():
    mode, path, dest, rev, run = sys.argv[1:]
    path, dest = Path(path), Path(dest)
    if mode == 'seal':
        raw = path.read_bytes()
        meta = metadata(raw,rev,run)
        rec = json.loads(path.with_suffix('.json').read_bytes())
        if not (rec['mode']=='native-only' and rec['prelink_skipped'] is True and
                rec['native_sha256']==rec['candidate_sha256']==meta['sha256']):
            raise ValueError('native record mismatch')
        header = json.dumps(meta,sort_keys=True).encode()
        data = SealedBox(PublicKey(PUBLIC)).encrypt(header+b'\n'+raw)
        dest.mkdir(exist_ok=False)
        (dest/'kernel.macho.sealed').write_bytes(data)
        (dest/'manifest.json').write_bytes(header)
        print(header.decode())
    elif mode == 'open':
        key = PrivateKey(base64.b64decode(sys.stdin.read().strip(),validate=True))
        header, raw = SealedBox(key).decrypt((path/'kernel.macho.sealed').read_bytes()).split(b'\n',1)
        if header != (path/'manifest.json').read_bytes() or json.loads(header)!=metadata(raw,rev,run):
            raise ValueError('kernel identity mismatch')
        with dest.open('xb') as out:
            out.write(raw)
    else:
        raise ValueError(mode)

if __name__ == '__main__':
    main()
