#!/usr/bin/env python3
"""Read stock image files only. No device I/O, no generated boot DTB."""
import argparse
import ctypes as c
import ctypes.util
import hashlib
import json
from pathlib import Path
import struct
import sys
import zlib


def check(ok, why):
    if not ok:
        raise ValueError(why)


def block(data, start, size):
    check(0 <= start <= len(data) and 0 < size <= len(data)-start, 'image bounds')
    return data[start:start+size]


def gpt(path):
    data = path.read_bytes()
    h = bytearray(block(data, 4096, 92))
    check(h[:8] == b'EFI PART' and struct.unpack_from('<I', h, 12)[0] == 92, 'GPT header')
    crc, = struct.unpack_from('<I', h, 16)
    h[16:20] = bytes(4)
    check(zlib.crc32(h) == crc, 'GPT header CRC')
    lba, count, size, crc = struct.unpack_from('<QIII', h, 72)
    check(size == 128 and 1 <= count <= 4096, 'GPT entries')
    entries = block(data, lba*4096, count*size)
    check(zlib.crc32(entries) == crc, 'GPT table CRC')
    result = {}
    for off in range(0, len(entries), size):
        entry = entries[off:off+size]
        if not any(entry[:16]):
            continue
        name = entry[56:].decode('utf-16-le').split('\0')[0]
        check(name not in result, 'duplicate GPT label')
        result[name] = struct.unpack_from('<QQ', entry, 32)
    return result


def trees(stock):
    v = (stock/'vendor_boot.img').read_bytes()
    check(v[:8] == b'VNDRBOOT' and struct.unpack_from('<II', v, 8) == (4,4096), 'vendor_boot v4')
    rd, = struct.unpack_from('<I', v, 24)
    header, length = struct.unpack_from('<II', v, 2096)
    check(header == 2128, 'vendor header size')
    dtbs = block(v, 4096 + ((rd+4095)//4096)*4096, length)
    entries = []
    while dtbs:
        magic, size = struct.unpack_from('>II', dtbs)
        check(magic == 0xd00dfeed and size >= 40, 'base FDT header')
        entries.append(block(dtbs, 0, size))
        dtbs = dtbs[size:]
    check(len(entries) == 7, 'unexpected vendor DTB count')
    d = (stock/'dtbo.img').read_bytes()
    magic,total,h,step,n,at,_,ver = struct.unpack_from('>8I', d)
    check(magic == 0xd7b7ab1e and h == 32 and step == 32 and n == 29 and at >= h, 'DTBO table')
    table = block(d, 0, total)
    size, offset = struct.unpack_from('>II', block(table, at, step*n), 14*step)
    check(offset >= at+n*step, 'overlay offset')
    overlay = block(table, offset, size)
    check(struct.unpack_from('>II', overlay) == (0xd00dfeed, size), 'overlay FDT header')
    return entries[2], overlay


def combine(base, overlay, library):
    # Only in-memory, one final overlay. Multi-valued exported symbols cause
    # FDT_ERR_BADVALUE; keep all __fixups__, __local_fixups__ and fragments.
    lib = c.CDLL(library or ctypes.util.find_library('fdt') or 'libfdt.so.1')
    ptr = c.c_void_p
    for func, types in [('fdt_check_full',[ptr,c.c_size_t]),('fdt_path_offset',[ptr,c.c_char_p]),
                        ('fdt_nop_node',[ptr,c.c_int]),('fdt_open_into',[ptr,ptr,c.c_int]),
                        ('fdt_overlay_apply',[ptr,ptr]),('fdt_pack',[ptr])]:
        getattr(lib, func).argtypes = types
    def ok(status):
        check(status >= 0, 'libfdt status '+str(status))
        return status
    b,ov = map(c.create_string_buffer,(base,overlay))
    ok(lib.fdt_check_full(b,len(base)))
    ok(lib.fdt_check_full(ov,len(overlay)))
    ok(lib.fdt_nop_node(ov,ok(lib.fdt_path_offset(ov,b'/__symbols__'))))
    out = c.create_string_buffer(4*1024*1024)
    ok(lib.fdt_open_into(b,out,len(out)))
    ok(lib.fdt_overlay_apply(out,ov))
    ok(lib.fdt_pack(out))
    return block(out.raw,0,struct.unpack_from('>I',out.raw,4)[0])


def indexed(root):
    def path(n):
        return path(n.parent)+'/'+n.name if n.parent else ''
    return {path(n):n for n in root.walk()}


def touch(nodes):
    path = '/soc/qcom,qupv3_1_geni_se@ac0000/spi@a90000'
    spi = nodes[path]
    check(spi.cells('reg') == [0xa90000,0x4000] and spi.cells('interrupts') == [0,357,4], 'SE4 resources')
    check(spi.strings('status') in (['ok'],['okay']), 'SE4 disabled')
    n = nodes[path+'/goodix-berlin@0']
    check(n.strings('compatible') == ['goodix,brl-d'], 'Goodix Berlin-D')
    for key, value in [('reg',0),('spi-max-frequency',20000000),('goodix,irq-flags',2),
                       ('goodix,panel-max-x',17856),('goodix,panel-max-y',39680)]:
        check(n.cells(key) == [value], key)
    tlmm = nodes['/soc/pinctrl@f000000'].scalar('phandle')
    for key, pin in [('goodix,irq-gpio',25),('goodix,reset-gpio',24),('iovdd-enable-gpio',59)]:
        check(n.cells(key) == [tlmm,pin,0], key)
    for key, name in [('config','goodix_cfg_group_9916r.bin'),('firmware','goodix_firmware_9916r.bin')]:
        check(n.strings('goodix,'+key+'-name') == [name],key)
    panel, = [p for p in nodes.values() if p.cells('phandle') == [n.scalar('panel')]]
    check(panel.strings('qcom,mdss-dsi-panel-name') == ['BF068_RM692H0_Full_Screen_MAGIC_DSC_FHD_6P7Inch'], 'panel link')
    modes = sorted(tuple(m.scalar('qcom,mdss-dsi-panel-'+k) for k in ('width','height','framerate'))
                   for m in panel.walk() if 'qcom,mdss-dsi-panel-width' in m.properties)
    check(modes == [(1116,2480,hz) for hz in (60,90,120)], 'display modes')
    for axis,pixels in [('x',1116),('y',2480)]:
        maximum = n.scalar('goodix,panel-max-'+axis)
        scaled = [min(pixels-1,v*pixels//maximum) for v in range(maximum+1)]
        check(scaled == [min(pixels-1,v//16) for v in range(maximum+1)], 'coordinate model')
    return modes


def run(a):
    sys.path.insert(0,str(a.unixnu.resolve()/'scripts'))
    from unixnu.devicetree import read_fdt
    g0,g4 = (gpt(a.stock/('gpt_main%d.bin'%i)) for i in [0,4])
    check(g0['userdata'] == (0x296328,0x296327), 'expected template, not live GPT')
    for key in ('boot_a','boot_b'):
        start,end = g4[key]
        check((end-start+1)*4096 == 96*1024**2, 'boot capacity')
    base,overlay = trees(a.stock)
    b,o = (indexed(read_fdt(t)) for t in (base,overlay))
    check(b[''].cells('qcom,msm-id') == [519,131072], 'SM8550 v2')
    check(o[''].cells('qcom,board-id') == [65544,0], 'board ID')
    check('/fragment@60:target:0' in o['/__fixups__'].strings('qupv3_se4_spi'), 'SE4 fixup')
    count = sum(v.count(b'\0')>1 for v in o['/__symbols__'].properties.values())
    check(count == 80, 'unexpected overlay symbols')
    merged = indexed(read_fdt(combine(base,overlay,a.libfdt)))
    fw = (a.uefi/'Resources/DTBs/nx729j.dtb').read_bytes()
    pins = json.loads((Path(__file__).resolve().parents[1]/'docs/pins.json').read_bytes())
    check(hashlib.sha256(fw).hexdigest() == pins['firmware_dtb_sha256'], 'UEFI FDT pin')
    u = indexed(read_fdt(fw))
    def regs(nodes):
        return {k:n.cells('reg') for k,n in nodes.items() if k.startswith('/reserved-memory/') and n.cells('reg')}
    check(len(regs(merged)) == 44 and regs(merged) == regs(u), 'reserved memory difference')
    modes = touch(merged)
    check(touch(u) == modes, 'mode mismatch')
    report = dict(scope='static analysis; symbol export omitted; not a boot DTB',
                  base_index=2,overlay_index=14,multivalue_symbols=count,
                  base_sha256=hashlib.sha256(base).hexdigest(),overlay_sha256=hashlib.sha256(overlay).hexdigest(),
                  fixed_regions=42,zero_placeholders=2,boot_slot_mib=96,live_userdata_size_known=False,
                  gpt_crc_ok=[0,4],touch='goodix,brl-d SE4 0xa90000 CS0',modes=modes,axis_model='16x clamped; offline')
    result = json.dumps(report,indent=2)
    print(result)
    if a.report:
        a.report.write_bytes((result+'\n').encode())


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    for k in ('stock','uefi','unixnu'):
        ap.add_argument('--'+k,type=Path,required=True)
    ap.add_argument('--libfdt')
    ap.add_argument('--report',type=Path)
    run(ap.parse_args())
