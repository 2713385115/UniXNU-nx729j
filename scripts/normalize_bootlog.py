"""Preserve diagnostic imports while making each visible to weak_defaults()."""
import hashlib
import re
import sys
from pathlib import Path

def normalize(raw):
    if hashlib.sha256(raw).hexdigest() != 'bde6e8109bcf44caaa03546e1957c9b9896d2b221198d1d25b20aed3f5093a1e':
        raise ValueError('unexpected pinned BootLog.c')
    attr = '__attribute__((weak_import))'
    groups = re.compile(r'^extern ((?:volatile )?(?:u?int(?:8|16|32|64)_t)) ([^;{}#]+);', re.M)
    def split(m):
        if attr not in m[2] or ',' not in m[2]:
            return m[0]
        names = []
        for item in m[2].split(','):
            v = re.fullmatch(r'(\w+(?:\[\d+\])*)\s+' + re.escape(attr), item.strip())
            if not v:
                raise ValueError('unexpected grouped weak declaration: ' + item)
            names.append(v[1])
        return '\n'.join('extern ' + m[1] + ' ' + n + ' ' + attr + ';' for n in names)
    return groups.sub(split, raw.decode()).encode()

if __name__ == '__main__':
    path = Path(sys.argv[1])
    path.write_bytes(normalize(path.read_bytes()))
