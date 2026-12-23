"""45M: read-only, allowlisted evidence collected after cloud.py prelink."""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tomllib

HERE = Path(__file__).resolve().parent
UNITS = ('register_crypto', 'prng_random', 'OSKext', 'startup', 'mac_base', 'bootstrap')
HEADERS = ('register_crypto.h', 'crypto_internal.h', 'crypto.h', 'IORPC.h',
           'OSKext.h', 'OSKextPrivate.h', 'prng.h', 'trust_caches.h', 'img4.h')
FLAGS = ('XNU_SOURCE_CORECRYPTO14', 'XNU_CRYPTO_BOOTSTRAP', 'XNU_NATIVE_AES',
         'XNU_NATIVE_TRUST_CACHE', 'XNU_TRUST_CACHE_RUNTIME', 'XNU_NATIVE_CS_HASH_CACHE',
         'XNU_DT_PANIC_REGION', 'XNU_ARM64_16K_PAGES', 'XNU_NATIVE_UFS')
QUAL = ('abi_qualified', 'runtime_qualified', 'loadable', 'source_inputs_modified')


def need(condition):
    if not condition:
        raise ValueError('inconsistent evidence')


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def head(path):
    value = subprocess.check_output(['git', '-C', str(path), 'rev-parse', 'HEAD'],
                                    stderr=subprocess.DEVNULL, text=True).strip()
    need(re.fullmatch('[a-f0-9]{40}', value))
    return value


def config(text):
    result = {}
    for line in text.splitlines():
        match = re.fullmatch(r'CONFIG_(XNU_\w+)=(y|n|0|1|"prelinked"|"source")', line.strip())
        if match and match[1] in FLAGS:
            result[match[1]] = match[2].strip('"')
        match = re.fullmatch(r'# CONFIG_(XNU_\w+) is not set', line.strip())
        if match and match[1] in FLAGS:
            result[match[1]] = 'n'
    return {k: result.get(k, 'unavailable') for k in FLAGS}


def defines(args):
    result = {}
    it = iter(args)
    for word in it:
        if word in ('-U', '-D'):
            word += next(it, '')
        if word[:2] not in ('-U', '-D'):
            continue
        name, sep, val = word[2:].partition('=')
        if name in FLAGS:
            result[name] = ('undefined' if word.startswith('-U') else
                            '1' if not sep else val if val in ('0', '1') else 'other')
    return result


def unit_names(unit):
    # XNU MakeInc.rule: config replaces only the last source character
    # with 'o'. -MJ appends .json and -MF substitutes the final o with d.
    need(unit in UNITS)
    source = unit + ('.cpp' if unit in ('OSKext', 'bootstrap') else '.c')
    return source, source[:-1]+'o', source[:-1]+'d'


def dep_list(text, unit):
    # Clang -MD -MP: one rule with continuations, followed by phony rules.
    rows = text.replace('\\\n', ' ').splitlines()
    need(rows and len(rows[0]) < 8_000_000)
    targets, sep, deps = rows[0].partition(':')
    _, obj_name, _ = unit_names(unit)
    need(sep and any(Path(x).name == obj_name for x in shlex.split(targets)))
    tokens = shlex.split(deps, comments=False)
    need(tokens and len(tokens) < 50000)
    return [x.replace('$$', '$') for x in tokens]


def under(parent, path):
    p = path.resolve(strict=True)
    need(p.is_relative_to(parent.resolve(strict=True)))
    return p


def unit_report(unit, obj, tree):
    source, obj_name, dep_name = unit_names(unit)
    recs = [p for p in obj.rglob(obj_name+'.json') if p.parent.name == 'DEVELOPMENT']
    row = {'record': 'unavailable' if not recs else 'ambiguous', 'deps': 'unavailable'}
    if len(recs) != 1:
        return row
    try:
        recipe = under(obj, recs[0])
        rec = json.loads(recipe.read_text().strip().rstrip(','))
        args = rec['arguments']
        need(isinstance(args, list) and all(isinstance(x, str) for x in args))
        need(Path(rec['file']).name == source)
        cwd = Path(rec['directory'])
        need(cwd.is_absolute())
        row.update(record='present', defines=defines(args))
        cwd = under(tree, cwd)
        sibling = recipe.with_name(dep_name)
        if not sibling.is_file():
            row['reason'] = 'depfile_missing'
            return row
        dep = under(obj, sibling)
        names = dep_list(dep.read_text(), unit)
        headers = sorted(set(x for x in names if x.endswith(('.h', '.hpp'))))
        need(headers)
        digests, skipped = {}, 0
        for name in headers:
            if Path(name).name not in HEADERS:
                continue
            try:
                h = under(tree, cwd / name)
                rel = h.relative_to(tree.resolve()).as_posix()
                need(h.is_file() and h.stat().st_size <= 8_000_000)
                need(re.fullmatch(r'[A-Za-z0-9_+./-]{1,260}', rel))
                need(h.name in HEADERS)
                digests[rel] = sha(h)
            except (OSError, ValueError, RuntimeError):
                skipped += 1
        row.update(deps='present', header_count=len(headers),
                   selected_headers=digests, unresolved_selected=skipped)
    except (OSError, TypeError, ValueError, KeyError, RuntimeError):
        if row['record'] != 'present':
            row['record'] = 'invalid'
        row['reason'] = 'incomplete_or_unreadable'
    return row


def summarize(record, output, expected):
    need(record['candidate_sha256'] == sha(output))
    need(record['candidate_bytes'] == output.stat().st_size)
    need(all(record[k] is False for k in QUAL))
    for key, target in [('components', 'components'), ('kernel_interfaces', 'interfaces')]:
        need(record[key] == expected[target])
        need(all(re.fullmatch(r'com\.apple\.[a-zA-Z0-9_.-]+', name) for name in record[key]))
    return dict(kernel_sha256=record['candidate_sha256'], components=record['components'],
                kernel_interfaces=record['kernel_interfaces'],
                qualification={k: record[k] for k in QUAL}, status='static_only',
                binding_count=len(record['bindings']) if isinstance(record.get('bindings'), list) else None)


def collect(u):
    profile = tomllib.loads((HERE/'profile.toml.in').read_text())
    q = json.loads((HERE/'qualification.json').read_bytes())
    work = u/'out/nx729j/ios-16.5-20F66/nx729j'
    tree = work/'tree'
    obj = (tree/profile['kernel']['prelink']['kernel']).parent
    dest = work/'kernel/kernel.macho'
    data = json.loads(dest.with_suffix('.json').read_bytes())
    report = summarize(data, dest, q['prelink_inventory'])
    rev = head(HERE)
    rid = os.environ['GITHUB_RUN_ID']
    need(re.fullmatch('[0-9]{1,24}', rid) and rev == os.environ['GITHUB_SHA'])
    source = head(tree/'.cache/xnu-work')
    need(source == profile['os']['xnu_revision'])
    tags = {k: profile['os'][k] for k in ('driverkit_tag', 'trustcache_tag')}
    need(all(re.fullmatch(r'xnu-[0-9.]+', v) for v in tags.values()))
    need(data['original_sha256'] == profile['kernel']['prelink']['kernelcache_sha256'])
    compiler = subprocess.check_output(['xcrun', '--sdk', 'iphoneos', 'clang', '--version'],
                                       text=True, stderr=subprocess.DEVNULL)
    version = re.search(r'clang version ([0-9.]+)', compiler)
    merged = work/'.config'
    report.update(schema=1, build='45M', run_id=rid, revision=rev, xnu_commit=source,
                  unixnu_commit=head(u), kit_commit=head(u/'kits/XnuPrelink'),
                  kernelcache_sha256=data['original_sha256'], profile_tags=tags,
                  sdk_clang_version=version[1] if version else 'unavailable',
                  merged_config=config(merged.read_text() if merged.is_file() else ''),
                  selected_header_names=HEADERS,
                  units={name:unit_report(name, obj, tree) for name in UNITS})
    return report


if __name__ == '__main__':
    try:
        output = Path('nx729j-45m-evidence.json')
        report = collect(Path(sys.argv[1]).resolve(strict=True))
        raw = json.dumps(report, sort_keys=True, indent=2, ensure_ascii=True) + '\n'
        need(len(raw) <= 131072)
        with output.open('x', encoding='ascii', newline='\n') as f:
            f.write(raw)
        found = sum(row['deps']=='present' for row in report['units'].values())
        print(f"::notice::45M static evidence sha256={sha(output)} deps={found}/{len(UNITS)} kernel={report['kernel_sha256']}")
        summary = os.getenv('GITHUB_STEP_SUMMARY')
        if summary:
            with open(summary, 'a', encoding='utf8') as s:
                print('### 45M / static build evidence (not runtime ABI validation)', file=s)
                print(f"Kernel SHA-256: {report['kernel_sha256']}", file=s)
                print(f"\nXNU: {report['xnu_commit']}; SDK clang: {report['sdk_clang_version']}", file=s)
                print('\n| Unit | Compile record | Dependencies | Selected headers | Unresolved |', file=s)
                print('|---|---|---|---|---|', file=s)
                for unit, row in report['units'].items():
                    hits = len(row['selected_headers']) if row['deps']=='present' else 'n/a'
                    print(f"| {unit} | {row['record']} | {row['deps']} | {hits} | "
                          f"{row.get('unresolved_selected', 'n/a')} |", file=s)
                print('\nOnly allowlisted headers counted. Missing data is not a pass.', file=s)
        if found != len(UNITS):
            gaps = ', '.join(k for k in UNITS if report['units'][k]['deps'] != 'present')
            print(f'::warning::45M: incomplete dependency evidence for {gaps}')
    except Exception as e:
        sys.exit('45M evidence unavailable: '+type(e).__name__)
