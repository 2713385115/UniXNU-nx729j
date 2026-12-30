"""NX729J 20F66 exit-trace channel: stage reviewed observation-only patches.

Runs in the disposable device checkout before cloud.py stage. Pins the three
reviewed patch files, adds the /chosen 16-byte zero placeholder, inserts
the XNU reader after nx729j-538-chosen, applies the control loader (no
exit-event registration and no writer) to every R4DarwinBoot stage/reference,
and makes the final FAT ADT check explicit.
"""
from pathlib import Path
import hashlib
import json
import py_compile
import tempfile
import tomllib

HERE = Path(__file__).resolve().parent
PATCHES = {
    'nx-exit-channel-profile.patch': '58003787c6d04fda0c155da14a449e38c2984e4a7334763f49afc9075a458f59',
    'nx-exit-channel-loader-control.patch': 'b319c8de8629b441594d9a453a9328da8a86a5fa0c2cc0a60735b6b234751311',
    'nx-exit-securedt.patch': '034966d6bb7d5bcd04b0c97b2f438fccdf543d7010a3af38a5cb1cd48fd9f5d4',
}


def once_replace(s, a, b, label):
    if s.count(a) != 1:
        raise SystemExit('NX729J exit-trace anchor drift: %s count=%d' % (label, s.count(a)))
    return s.replace(a, b, 1)


def stage_profile():
    p = HERE / 'profile.toml.in'
    s = p.read_text(encoding='utf-8')
    if '"nx729j-ufs-exit-trace"' not in s:
        s = once_replace(s, '[adt.chosen.bytes]\n',
                         '[adt.chosen.bytes]\n"nx729j-ufs-exit-trace" = "' + '00' * 16 + '"\n',
                         'profile.toml.in')
        p.write_text(s, encoding='utf-8', newline='\n')
    section = s.split('[adt.chosen.bytes]', 1)[1].split('\n[', 1)[0]
    prop = tomllib.loads(section)['nx729j-ufs-exit-trace']
    if bytes.fromhex(prop) != bytes(16):
        raise SystemExit('NX729J exit-trace profile placeholder is not 16 zero bytes')


def stage_series():
    p = HERE / 'series'
    s = p.read_text(encoding='utf-8')
    if 'nx-exit-securedt.patch' not in s:
        s = once_replace(s, 'nx729j-538-chosen.patch\n',
                         'nx729j-538-chosen.patch\nnx-exit-securedt.patch\n', 'series')
        p.write_text(s, encoding='utf-8', newline='\n')
    lines = [x for x in s.splitlines() if not x.startswith('#')]
    i = lines.index('nx729j-538-chosen.patch')
    if lines[i + 1] != 'nx-exit-securedt.patch':
        raise SystemExit('NX729J exit-trace patch is not immediately after 538-chosen')


def stage_verify():
    p = HERE / 'verify.py'
    s = p.read_text(encoding='utf-8')
    if 'EXITTRACE_PATCH' not in s:
        s = once_replace(s, "CHOSEN538 = HERE/'nx729j-538-chosen.patch'\n",
                         "CHOSEN538 = HERE/'nx729j-538-chosen.patch'\n"
                         "EXITTRACE_PATCH = HERE/'nx-exit-securedt.patch'\n", 'verify constant')
        s = once_replace(s, 'ADT_OBSERVER, CHOSEN538, INSET_PATCH, SNAPSHOT_PATCH):',
                         'ADT_OBSERVER, CHOSEN538, EXITTRACE_PATCH, INSET_PATCH, SNAPSHOT_PATCH):',
                         'verify stage tuple')
        s = once_replace(s, 'CHOSEN538.stem,INSET_PATCH.stem',
                         'CHOSEN538.stem,EXITTRACE_PATCH.stem,INSET_PATCH.stem',
                         'verify order')
        p.write_text(s, encoding='utf-8', newline='\n')
    if s.count('EXITTRACE_PATCH') != 3:
        raise SystemExit('NX729J exit-trace verify.py wiring count unexpected: %d' % s.count('EXITTRACE_PATCH'))


def stage_qualification():
    p = HERE / 'qualification.json'
    j = json.loads(p.read_text(encoding='utf-8'))
    ordered = j['ordered_apply_only']
    if 'nx-exit-securedt' not in ordered:
        i = ordered.index('nx729j-538-chosen')
        ordered.insert(i + 1, 'nx-exit-securedt')
    j['profile']['planned_patch_count'] = len(ordered)
    p.write_text(json.dumps(j, indent=2) + '\n', encoding='utf-8', newline='\n')


def stage_r4_driver():
    p = HERE / 'r4_driver.py'
    s = p.read_text(encoding='utf-8')
    if 'nx-exit-channel-loader-control.patch' not in s:
        a = '    for name,s in new.items():(out/DR/name).write_bytes(s.encode())\n    return patch.encode()\n'
        b = (
            '    for name,s in new.items():(out/DR/name).write_bytes(s.encode())\n'
            '    import subprocess as _nx_subprocess\n'
            "    _nx_loader = Path(__file__).resolve().parent / 'nx-exit-channel-loader-control.patch'\n"
            "    _nx_st = _nx_subprocess.run(['git','apply',str(_nx_loader)],cwd=str(out/DR),capture_output=True,text=True)\n"
            "    _nx_text = (out/DR/'DarwinBoot.c').read_text()\n"
            "    _nx_bad = any(_t in _nx_text for _t in ('nx_exit_mark','NxExitNotify','TraceEvent','gBS->CreateEvent','CloseEvent'))\n"
            "    if (_nx_st.returncode != 0 or _nx_bad or (out/DR/'nx-exit-mark.h').exists()\n"
            "            or 'TraceOffset != MAX_UINTN' not in _nx_text\n"
            "            or 'TreeSize < 16 || TraceOffset > TreeSize - 16' not in _nx_text):\n"
            "        raise ValueError('nx-exit control loader patch failed: ' + (_nx_st.stderr or _nx_st.stdout)[-300:])\n"
            '    return patch.encode()\n'
        )
        s = once_replace(s, a, b, 'r4_driver stage')
        p.write_text(s, encoding='utf-8', newline='\n')

def stage_handoff():
    p = HERE / 'handoff.py'
    s = p.read_text(encoding='utf-8')
    if 'NX729J exit-trace' not in s:
        s = once_replace(s,
                         'typedef size_t UINTN; typedef int BOOLEAN; typedef char CHAR8; typedef int EFI_STATUS;\n#define STATIC static\n',
                         'typedef size_t UINTN; typedef int BOOLEAN; typedef char CHAR8; typedef int EFI_STATUS;\ntypedef void *EFI_EVENT;\n#define EFIAPI __attribute__((unused))\n#define STATIC static\n',
                         'handoff shim')
        s = once_replace(s,
                         '  UINTN x=MAX_UINTN, cap=0, in=MAX_UINTN;\n',
                         '  UINTN x=MAX_UINTN, cap=0, in=MAX_UINTN, tr=MAX_UINTN;\n',
                         'handoff locals')
        s = once_replace(s,
                         '  if(!AdtNode(tree,size,&at,0,3,&r,&t,&a,&p,&window,&floor,&packed,&x,&cap,&in)\n',
                         '  if(!AdtNode(tree,size,&at,0,3,&r,&t,&a,&p,&window,&floor,&packed,&x,&cap,&in,&tr)\n',
                         'handoff call')
        s = once_replace(s,
                         '     t==MAX_UINTN || !IsZeroBuffer(tree+t,16) || !IsZeroBuffer(tree+p,16)) return 3;\n',
                         '     t==MAX_UINTN || tr==MAX_UINTN || !IsZeroBuffer(tree+tr,16) || !IsZeroBuffer(tree+t,16) || !IsZeroBuffer(tree+p,16)) return 3;\n',
                         'handoff probe condition')
        a = '        if fat:\n            import fat_probe\n            tree = fat_probe.build(ctx,tmp,image,tree,cache,identity=identity)\n'
        b = (
            '        if fat:\n            import fat_probe\n            tree = fat_probe.build(ctx,tmp,image,tree,cache,identity=identity)\n'
            '            # NX729J exit-trace: parse the final FAT ADT before sealing.\n'
            '            from verify import read_apple as _nx_read_apple\n'
            "            _nx_prop = _nx_read_apple(tree)['/device-tree/chosen'].get('nx729j-ufs-exit-trace')\n"
            '            if _nx_prop != bytes(16):\n'
            "                raise ValueError('final FAT ADT exit-trace property missing or not 16 zero bytes')\n"
            "            print('NX729J exit-trace FAT ADT: len=16 all_zero=True tree_sha256=' + hashlib.sha256(tree).hexdigest())\n"
        )
        s = once_replace(s, a, b, 'handoff final FAT ADT check')
        p.write_text(s, encoding='utf-8', newline='\n')


def compile_check():
    with tempfile.TemporaryDirectory() as td:
        for name in ('verify.py', 'r4_driver.py', 'handoff.py'):
            py_compile.compile(str(HERE / name), cfile=str(Path(td) / (name + 'c')), doraise=True)


def main():
    for name, want in PATCHES.items():
        path = HERE / name
        if not path.is_file():
            raise SystemExit('NX729J exit-trace patch missing: ' + name)
        got = hashlib.sha256(path.read_bytes()).hexdigest()
        if got != want:
            raise SystemExit('NX729J exit-trace patch digest mismatch: %s %s' % (name, got))
    stage_profile()
    stage_series()
    stage_verify()
    stage_qualification()
    stage_r4_driver()
    stage_handoff()
    compile_check()
    print('NX729J exit-trace control staging passed: profile placeholder, XNU reader after 538-chosen, '
          'control loader without NxExitNotify event registration on stage/reference, final FAT ADT check and host probe signature updated.')


if __name__ == '__main__':
    main()
