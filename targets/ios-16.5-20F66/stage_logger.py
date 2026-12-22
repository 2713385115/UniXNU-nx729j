"""Stage the RAM-only Advanced Logger in a disposable 20F66 firmware tree."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
PLATFORM = 'Platforms/ZTE/nx729jPkg/nx729j.'
PLUGIN = 'UniXNUPkg/Driver/AdvancedLogDxe/AdvancedLogDxe.inf'
DEBUG = 'DebugLib|AdvLoggerPkg/Library/BaseDebugLibAdvancedLogger/BaseDebugLibAdvancedLogger.inf'
CLIENTS = (
    'UniXNUPkg/Application/UniXNU/UniXNU.inf',
    'UniXNUPkg/Driver/UniXNUDxe/UniXNUDxe.inf',
    'UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.inf',
    'DarwinBootPkg/Driver/DarwinBoot.inf',
)
LIBS = """  AdvancedLoggerHdwPortLib|AdvLoggerPkg/Library/AdvancedLoggerHdwPortLib/AdvancedLoggerHdwPortLib.inf
  AdvancedLoggerAccessLib|AdvLoggerPkg/Library/AdvancedLoggerAccessLib/AdvancedLoggerAccessLib.inf
  AssertLib|AdvLoggerPkg/Library/AssertLib/AssertLib.inf
  QrEncoderLib|MsGraphicsPkg/Library/QrEncoderLib/QrEncoderLib.inf
"""
CORE = """
[LibraryClasses.AARCH64.DXE_CORE]
  """ + DEBUG + """
  AdvancedLoggerLib|AdvLoggerPkg/Library/AdvancedLoggerLib/DxeCore/AdvancedLoggerLib.inf
"""
PCDS = """  gUniXNUPkgTokenSpaceGuid.PcdUniXNUDeviceModel|"NX729J"
  gAdvLoggerPkgTokenSpaceGuid.PcdAdvancedLoggerPages|64
"""
# Keep the serial framebuffer implementation for other components. Include
# DEBUG_INFO (0x40) for UniXNU without increasing unrelated firmware traffic.
OVERRIDE = """ {
    <LibraryClasses>
      """ + DEBUG + """
      AdvancedLoggerLib|AdvLoggerPkg/Library/AdvancedLoggerLib/Dxe/AdvancedLoggerLib.inf
    <PcdsFixedAtBuild>
      gEfiMdePkgTokenSpaceGuid.PcdDebugPrintErrorLevel|0x8007EE4F
  }
"""
EXPECTED = {'dsc':'1947630c5cbec1966aa5c953883d0352a3de3edc3273a6e98b5e9196ae93b4e2', 'fdf':'19a70f41a45cc9f499d025bd537fcf833837aaa485658eb2b8440707f0514dc6'}


def need(condition, message):
    if not condition:
        raise ValueError(message)


def once(text, token, replacement):
    need(text.count(token) == 1, 'unexpected source: '+token)
    return text.replace(token, replacement)


def overlay(dsc, fdf):
    dsc = once(dsc, '[PcdsFixedAtBuild]\n', '[PcdsFixedAtBuild]\n'+PCDS)
    dsc = once(dsc, '[LibraryClasses]\n', '[LibraryClasses]\n'+LIBS)
    dsc = once(dsc, '[Components]\n', CORE+'\n[Components]\n  '+PLUGIN+'\n')
    for path in CLIENTS:
        dsc = once(dsc, '  '+path+'\n', '  '+path+OVERRIDE)
    fdf = once(fdf, '  # UniXNU boot manager\n',
               '  # UniXNU boot manager\n  INF '+PLUGIN+'\n')
    return {'dsc':dsc.encode(), 'fdf':fdf.encode()}


def stage(fw, probe):
    pins = ROOT/'docs/pins.json'
    staged = probe/'docs/pins.json'
    need(probe.resolve() != ROOT and not staged.samefile(pins), 'disposable board required')
    need(staged.read_bytes() == pins.read_bytes(), 'unexpected staged pins')
    obj = json.loads(pins.read_bytes())
    rev = subprocess.check_output(['git','-C',str(fw),'rev-parse','HEAD'],text=True).strip()
    need(rev == obj['uefi'], 'wrong firmware')
    hashes = obj['firmware_after_patch_lf']
    for name, expected in hashes.items():
        need(hashlib.sha256((fw/name).read_text().encode()).hexdigest() == expected, name)
    outputs = overlay(*[(fw/(PLATFORM+ext)).read_text() for ext in ('dsc','fdf')])
    for ext, data in outputs.items():
        need(hashlib.sha256(data).hexdigest() == EXPECTED[ext], 'logger overlay drift: '+ext)
        hashes[PLATFORM+ext] = EXPECTED[ext]
    for ext, data in outputs.items():
        (fw/(PLATFORM+ext)).write_bytes(data)
    staged.write_text(json.dumps(obj,indent=2)+'\n',encoding='utf8')
    print('NX729J DEBUG: staged DXE memory logger and Tools QR exporter; no storage writer')


if __name__ == '__main__':
    stage(*map(Path,sys.argv[1:]))
