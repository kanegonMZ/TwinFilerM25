"""Read-only verification of the synthetic TEST tree on an ejected D88."""
from pathlib import Path
import argparse
import struct


def decode(image):
    sectors = {}
    for track in range(160):
        p = struct.unpack_from('<I', image, 0x20 + track * 4)[0]
        for _ in range(16):
            c, h, r, n = image[p:p+4]
            size = struct.unpack_from('<H', image, p+14)[0]
            assert n == 1 and size == 256
            lba = (c * 2 + (h ^ 1)) * 16 + r - 1
            assert lba not in sectors
            sectors[lba] = bytes(v ^ 255 for v in image[p+16:p+272])
            p += 272
    return b''.join(sectors[i] for i in range(2560))


def entries(raw, sector):
    result = {}
    for i in range(64):
        e = raw[sector*256+i*32:sector*256+(i+1)*32]
        if 1 <= e[0] < 16:
            name = e[1:18].split(b'\r', 1)[0].decode('cp932')
            if name not in ('.', '..'):
                assert name not in result
                result[name] = e
    return result


def payload(raw, e):
    size, = struct.unpack_from('<H', e, 20)
    sector, = struct.unpack_from('<H', e, 30)
    if e[0] in (1, 2):
        return raw[sector*256:sector*256+size]
    if e[0] == 3:
        out = bytearray()
        seen = set()
        while sector:
            assert sector not in seen, 'BSD chain loop'
            seen.add(sector)
            out += raw[sector*256:sector*256+254]
            sector, = struct.unpack_from('<H', raw, sector*256+254)
        assert len(out) >= size
        return bytes(out[:size])
    if e[0] == 4:
        out = bytearray()
        for i in range((size*32+4095)//4096):
            block, = struct.unpack_from('<H', raw, sector*256+i*2)
            assert block
            out += raw[block*256:block*256+4096]
        return bytes(out[:size*32])
    raise AssertionError(f'Unsupported mode {e[0]}')


def compare_tree(source, target, src_dir, dst_dir, path='TEST'):
    src, dst = entries(source, src_dir), entries(target, dst_dir)
    assert src.keys() == dst.keys(), (path, src.keys(), dst.keys())
    count = 0
    for name, a in src.items():
        b = dst[name]
        label = path+'/'+name
        assert a[:30] == b[:30], (label, 'entry bytes 00h..1Dh')
        assert a[18]&1 == b[18]&1, (label, 'protect')
        assert a[26:30] == b[26:30], (label, 'timestamp')
        if a[0] == 15:
            count += compare_tree(source, target, int.from_bytes(a[30:32], 'little'),
                                  int.from_bytes(b[30:32], 'little'), label)
        else:
            assert a[20:26] == b[20:26], (label, 'length/load/execute')
            assert payload(source, a) == payload(target, b), (label, 'content')
            count += 1
        print('OK', label)
    return count


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('source', type=Path)
    ap.add_argument('target', type=Path)
    args = ap.parse_args()
    src, dst = [decode(p.read_bytes()) for p in (args.source, args.target)]
    a, b = [entries(raw, 16)['TEST'] for raw in (src, dst)]
    assert a[0] == b[0] == 15
    assert a[:30] == b[:30], 'TEST directory entry bytes 00h..1Dh'
    n = compare_tree(src, dst, int.from_bytes(a[30:32], 'little'),
                     int.from_bytes(b[30:32], 'little'))
    print(f'Verified {n} files, names, bytes, types, metadata and directory timestamps')


if __name__ == '__main__':
    main()
