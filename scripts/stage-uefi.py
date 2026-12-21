#!/usr/bin/env python3
"""Apply the device patch only to a disposable clean firmware checkout."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

d = Path(__file__).resolve().parents[1]
pins = json.loads((d/'docs/pins.json').read_bytes())
ap = argparse.ArgumentParser()
ap.add_argument('checkout', type=Path)
f = ap.parse_args().checkout.resolve()


def git(*args):
    return subprocess.check_output(['git','-C',str(f),*args],text=True).strip()


if git('rev-parse','HEAD') != pins['uefi'] or git('status','--porcelain'):
    raise SystemExit('Need a fresh, clean pinned firmware checkout')
patch = d/'patches/uefi/0001-nx729j-unixnu.patch'
if hashlib.sha256(patch.read_bytes()).hexdigest() != pins['firmware_patch_sha256']:
    raise SystemExit('Unexpected device patch')
for path in pins['firmware_after_patch_lf']:
    file = f/path
    file.write_bytes(file.read_bytes().replace(b'\r\n',b'\n'))
git('-c','core.autocrlf=false','apply','--check',str(patch))
git('-c','core.autocrlf=false','apply',str(patch))
for path, expected in pins['firmware_after_patch_lf'].items():
    if hashlib.sha256((f/path).read_bytes()).hexdigest() != expected:
        raise SystemExit('Patched file mismatch: '+path)
print('NX729J UEFI source ready; no image generated')
