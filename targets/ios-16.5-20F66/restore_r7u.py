"""Restore verified original R7U archive into a fresh step-14 roots directory."""
import hashlib,json,sys,zipfile
from pathlib import Path
from io import BytesIO
pin="c9a558cd847dc556020607db410e5aba16e7d9b13e4b27c5e3643d89ed43ceed"
def sha(b):return hashlib.sha256(b).hexdigest()
def restore(src,dst):
    raw=src.read_bytes()
    if sha(raw)!=pin:raise ValueError("archive digest mismatch")
    with zipfile.ZipFile(BytesIO(raw)) as z:
        names={"os.dmg","systemos.dmg","uuids.json"}|{v+"/"+f for v in ("OS","SystemOS") for f in ("hashes.bin","header.bin","manifest.bin","manifest.json","signature.bin","trusted-key.bin","verification.json")}
        if sorted(z.namelist())!=sorted(names):raise ValueError("unexpected archive inventory")
        data={k:z.read(k) for k in names}
    for v in ("OS","SystemOS"):
        m=json.loads(data[v+"/manifest.json"]); q=json.loads(data[v+"/verification.json"])
        if not (sha(data[v.lower()+".dmg"])==m["image_sha256"]==q["image_sha256"] and sha(data[v+"/trusted-key.bin"])==m["trusted_key_sha256"]==q["trusted_key_sha256"] and sha(data[v+"/hashes.bin"])==m["hash_table_sha256"] and m["volume_uuid"]==q["volume_uuid"]):raise ValueError(v+" inconsistent")
    dst.mkdir(exist_ok=False)
    for k,b in data.items():
        f=dst/k;f.parent.mkdir(exist_ok=True);f.write_bytes(b)
    print("restored 17 pinned entries; both image/key digests and UUIDs consistent")
if __name__=="__main__":restore(*map(Path,sys.argv[1:]))
