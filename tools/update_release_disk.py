"""Refresh the two TwinFiler objects in the existing release D88."""

import argparse
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import struct
from tempfile import NamedTemporaryFile

from build import ARGO_NAME, BUILD, ROOT, TOOL_NAME, pack_date


def sector_offsets(image):
    if len(image) < 0x2B0 or struct.unpack_from('<I', image, 0x1C)[0] != len(image):
        raise ValueError('Expected one D88 volume')
    offsets = {}
    for track, pos in enumerate(struct.unpack_from('<160I', image, 0x20)):
        if not 0x2B0 <= pos <= len(image)-16:
            raise ValueError('Invalid track offset in release D88')
        count, = struct.unpack_from('<H', image, pos+4)
        if count not in (16, 18):
            raise ValueError('Expected 16 or 18 physical sectors per track')
        for _ in range(count):
            if pos+272 > len(image):
                raise ValueError('Truncated sector in release D88')
            c, h, r, n = image[pos:pos+4]
            size, = struct.unpack_from('<H', image, pos+14)
            if (c*2+h != track or h > 1 or n != 1 or size != 256
                    or not 1 <= r <= count):
                raise ValueError('Invalid sector in release D88')
            # On 18-sector tracks, M25 uses only sector IDs 1 through 16.
            if r <= 16:
                lba = (c*2+(h^1))*16+r-1
                if lba in offsets or image[pos+8]:
                    raise ValueError('Duplicate or unreadable logical sector')
                offsets[lba] = pos+16
            pos += 272
    if len(offsets) != 2560:
        raise ValueError('Missing logical sectors')
    return offsets


def replace_programs(image, programs, timestamp):
    offsets = sector_offsets(image)
    raw = bytearray()
    for lba in range(2560):
        start = offsets[lba]
        raw.extend(v ^ 255 for v in image[start:start+256])
    if raw[0] not in (1, 4) or raw[4096] != 0x80:
        raise ValueError('Unsupported M25 root directory')
    bitmap = raw[15*256:16*256]
    first = bitmap[1]
    used, total = struct.unpack_from('<HH', bitmap, 2)
    if bitmap[0] != 1 or bitmap[255] != 1 or not 24 <= first <= used <= total <= 1280:
        raise ValueError('Unsupported M25 allocation bitmap')
    allocated = [bool(bitmap[6+bit//8] & (1 << (bit%8))) for bit in range(total-first)]
    if first + sum(allocated) != used:
        raise ValueError('Inconsistent allocation bitmap')

    for name, payload, address in programs:
        encoded = name.encode('ascii')
        matches = [p for p in range(4096,6144,32)
                   if 0 < raw[p] < 16 and raw[p+1:p+18].split(b'\r',1)[0] == encoded]
        if len(matches) != 1:
            raise ValueError(f'Expected exactly one entry for {name}')
        p = matches[0]
        old_size, load, run = struct.unpack_from('<HHH', raw, p+20)
        sector, = struct.unpack_from('<H', raw, p+30)
        old_start = sector//2-first
        old_count = (old_size+511)//512
        old_stop = old_start+old_count
        if (raw[p] != 1 or (load,run) != (address,address) or not old_size
                or sector % 2 or not 0 <= old_start < old_stop <= len(allocated)
                or not all(allocated[old_start:old_stop])):
            raise ValueError(f'Invalid object entry or allocation for {name}')
        count = (len(payload)+511)//512
        if not 0 < len(payload) <= min(0xFFFF,0x10000-address):
            raise ValueError(f'Invalid payload size for {name}')
        allocated[old_start:old_stop] = [False]*old_count
        new_start = find_space(allocated, count, old_start)
        if new_start is None:
            raise ValueError(f'No contiguous space for {name}')
        allocated[new_start:new_start+count] = [True]*count
        new_sector = (first+new_start)*2
        start = new_sector*256
        raw[start:start+len(payload)] = payload
        struct.pack_into('<H', raw, p+20, len(payload))
        raw[p+26:p+30] = timestamp
        struct.pack_into('<H', raw, p+30, new_sector)

    for bit, in_use in enumerate(allocated):
        index, mask = 6+bit//8, 1 << (bit%8)
        bitmap[index] = bitmap[index] | mask if in_use else bitmap[index] & ~mask
    struct.pack_into('<H', bitmap, 2, first+sum(allocated))
    raw[15*256:16*256] = bitmap
    result = bytearray(image)
    for lba, offset in offsets.items():
        result[offset:offset+256] = bytes(v ^ 255 for v in raw[lba*256:(lba+1)*256])
    return bytes(result)


def find_space(allocated, count, preferred):
    if preferred+count <= len(allocated) and not any(allocated[preferred:preferred+count]):
        return preferred
    run = 0
    for i, busy in enumerate(allocated):
        run = 0 if busy else run+1
        if run == count:
            return i-count+1
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('disk', type=Path, nargs='?', default=ROOT/'TwinFilerM25.d88')
    args = parser.parse_args()
    programs = [
        (TOOL_NAME, (BUILD/f'{TOOL_NAME}.bin').read_bytes(), 0xD000),
        (ARGO_NAME, (BUILD/f'{ARGO_NAME}.ARGO').read_bytes(), 0),
    ]
    now = datetime.now(timezone(timedelta(hours=9)))
    original = args.disk.read_bytes()
    updated = replace_programs(original, programs, pack_date(now))
    if updated != original:
        path = None
        try:
            with NamedTemporaryFile(dir=args.disk.parent, delete=False) as staged:
                path = Path(staged.name)
                staged.write(updated)
            if args.disk.read_bytes() != original:
                raise OSError('Release disk changed while preparing the update')
            os.replace(path, args.disk)
        finally:
            if path is not None:
                path.unlink(missing_ok=True)
    print(f'Updated {args.disk.name}: {TOOL_NAME}, {ARGO_NAME} ({now:%Y-%m-%d %H:%M} JST)')


if __name__ == '__main__':
    main()
