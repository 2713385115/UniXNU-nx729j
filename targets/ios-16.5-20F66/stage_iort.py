"""Apply only in an isolated staged DarwinBootPkg/Driver, never to upstream."""
import hashlib, pathlib, subprocess, tempfile
P=pathlib.Path
PIN="d48e5cd6f6218bc637d1d2ec761cee7f335e1fa7770ade944bbeb97a1fc9dbe5"
def stage_iort(driver, patch):
    delta=P(patch).read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(delta).hexdigest()!=PIN: raise ValueError("unexpected iort patch")
    src=driver/"DarwinBoot.c"; hdr=driver/"nx-iort-probe.h"
    if hdr.exists() or "NX729J R4 8796" not in src.read_text():raise ValueError("expected fresh R4 module")
    with tempfile.TemporaryDirectory() as t:
        tmp=P(t); (tmp/src.name).write_bytes(src.read_bytes())
        subprocess.run(["git","apply","--no-index","--whitespace=error","-"],input=delta,cwd=t,check=True)
        code=(tmp/src.name).read_text()
        probe=code.index("= NxIortProbe ("); ebs=code.index("Status = gBS->ExitBootServices",probe)
        assert code.count("= NxIortProbe (")==1 and probe<code.index("Status = gBS->GetMemoryMap",probe)<ebs
        hdr.write_bytes((tmp/hdr.name).read_bytes());src.write_bytes((tmp/src.name).read_bytes())
