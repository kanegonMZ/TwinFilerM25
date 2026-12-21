"""Build the native SYSLOADER ARGO format, independently of CALL edition.

Header and relocation records follow Oh!MZ 1987-11 pp.74-76. No vendor
binary is embedded. The host installer operates on a separate disk copy.
"""
from pathlib import Path
import re
import struct
import subprocess
from build import ROOT, BUILD, ARGO_NAME
from messages import write_asm_messages


def assemble(origin, *, work=0xA000):
    source = (ROOT/'src/filer.asm').read_text('ascii')
    source = source.replace('        ORG     0D000h',
        f'        ORG {origin}\nargo_image_start:\n        RET\n        JP argo_invoke')
    source = source.replace('code_end:\n', '        INCLUDE "src/argo.asm"\ncode_end:\n')
    source = source.replace('WORKBASE EQU    0A000h', f'WORKBASE EQU {work}')
    source = source.replace('DATA    EQU     08000h', 'DATA EQU WORKBASE')
    path = ROOT/f'tmp/argo-{origin:04x}.asm'
    path.write_text(source, 'ascii')
    binary = path.with_suffix('.bin')
    subprocess.run([str(ROOT/'参考/z80as/z80as.exe'), '-l', '-x', '-o', str(binary),
                    str(path)], cwd=ROOT, check=True)
    labels = {n:int(v,16) for n,v in re.findall(r'^(\S+)\s+EQU\s+0([0-9A-F]+)H',
                                            path.with_suffix('.lst').read_text(), re.M)}
    payload = binary.read_bytes()
    assert len(payload) == labels['code_end']-origin
    return payload+bytes(labels['data_end']-labels['code_end']), labels


def relocations(a, b, delta):
    if len(a) != len(b):
        raise ValueError('Assembly size depends on placement')
    result, i = [], 0
    while i < len(a):
        if a[i] == b[i]:
            i += 1
        elif i+1 < len(a) and (int.from_bytes(b[i:i+2], 'little')-
                             int.from_bytes(a[i:i+2], 'little')) & 65535 == delta:
            result.append(i)
            i += 2
        else:
            raise ValueError(f'Non-word relocation at {i:04X}')
    return result


def relocate(image, records, base):
    result = bytearray(image)
    for offset in records:
        value = int.from_bytes(image[offset:offset+2], 'little')
        struct.pack_into('<H', result, offset, (value+base)&65535)
    return bytes(result)


def window_patches(original, alternate):
    # Moving a window by one page changes address high bytes by 32,
    # and changes page numbers and map-table indices by one.
    for offset, (a, b) in enumerate(zip(original, alternate, strict=True)):
        if a != b:
            delta = (b-a) & 255
            if offset >= 0x4000 or delta not in (1, 32):
                raise ValueError(f'Unexpected window reference at {offset:04X}')
            yield offset | (0x4000 if delta == 1 else 0)


def main():
    write_asm_messages()
    BUILD.mkdir(exist_ok=True)
    (ROOT/'tmp').mkdir(exist_ok=True)
    a, labels = assemble(0)
    b, _ = assemble(0x101)
    records = relocations(a, b, 0x101)
    # Validate a third origin, including carry changes in low address bytes.
    c, _ = assemble(0x202)
    assert relocate(a, records, 0x101) == b
    assert relocate(a, records, 0x202) == c
    work, _ = assemble(0, work=0xC000)
    patches = list(window_patches(a, work))
    assert not set(records) & {value & 0x3FFF for value in patches}
    for page in (4, 6, 7):
        expected, _ = assemble(0, work=page*8192)
        patched = bytearray(a)
        for value in patches:
            delta = page-5
            offset = value & 0x3FFF
            patched[offset] = (patched[offset]+delta*(1 if value & 0x4000 else 32)) & 255
        assert patched == expected, page
    # Restore the origin-zero listing after the alternate assemblies.
    assemble(0)
    a += struct.pack(f'<{len(patches)+2}H', len(a)+2*(len(patches)+2)-1, *patches, 0xFFFF)
    assert len(a)+74 <= 0x74E0, 'ARGO body does not fit in the loader area'
    table = b''.join(struct.pack('<HH', o, int.from_bytes(a[o:o+2], 'little'))
                     for o in records)
    header = bytearray(256)
    header[0] = 0x40
    struct.pack_into('<HH', header, 1, 0, 1)  # RET initialization; JP invocation
    header[8:15] = bytes([255])*7
    header[9] = 1  # Standard IOCS device work at MM1=RAM block 1.
    struct.pack_into('<H', header, 15, 256+len(table))
    # Approved 24x20 bitmap: bold TF, both F bars thick, small M25 badge.
    icon = (ROOT/'src/assets/twinfiler-m25-icon.bin').read_bytes()
    assert len(icon) == 60
    header[196:256] = icon
    result = bytes(header)+table+a
    assert len(result) <= 32768
    (BUILD/f'{ARGO_NAME}.ARGO').write_bytes(result)
    (BUILD/'MZFILER.ARGO').write_bytes(result)  # Host-side compatibility alias.
    (BUILD/'ARGO-body.bin').write_bytes(a)
    (BUILD/'ARGO-body.lst').write_text((ROOT/'tmp/argo-0000.lst').read_text(), 'utf-8')
    print(f'ARGO: file {len(result)} bytes; resident {len(a)}; relocations {len(records)}')


if __name__ == '__main__':
    main()
