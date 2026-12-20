"""Install TwinFiler M25 into a NEW copy of a standard SYSLOADER D88.

The input image is never changed. Slot 1 is required: the native loader
packs it immediately below algo manager, above our MM4/MM5 buffers.
"""
import argparse
from pathlib import Path
import struct
from build import entry, ARGO_NAME, TOOL_NAME


def sectors(image):
    if len(image) < 0x2B0 or struct.unpack_from('<I', image, 0x1C)[0] != len(image):
        raise ValueError('Expected a single-volume D88')
    result = {}
    for t in range(160):
        pos = struct.unpack_from('<I', image, 0x20+4*t)[0]
        if not pos:
            continue
        count = struct.unpack_from('<H', image, pos+4)[0]
        for _ in range(count):
            c,h,r,n = image[pos:pos+4]
            size = struct.unpack_from('<H', image, pos+14)[0]
            if n != 1 or size != 256 or image[pos+8]:
                raise ValueError('Expected error-free MZ-2500 256-byte sectors')
            lba = c*32+(h^1)*16+r-1
            if lba in result:
                raise ValueError('Duplicate sector')
            result[lba] = pos+16
            pos += 16+size
    if set(result) != set(range(2560)):
        raise ValueError('Expected a standard 640KiB disk')
    return result


def install(image, argo, m25_only=False, filer_only=False, *, call_binary=None):
    if len(argo) < 256 or argo[0] != 0x40:
        raise ValueError('Invalid ARGO header')
    body_start = struct.unpack_from('<H', argo, 15)[0]
    if not 256 <= body_start < len(argo) <= 32768 or (body_start-256)%4:
        raise ValueError('Invalid ARGO relocation area')
    for pos in range(256,body_start,4):
        offset,value = struct.unpack_from('<HH',argo,pos)
        if body_start+offset+2 > len(argo) or int.from_bytes(argo[body_start+offset:body_start+offset+2],'little') != value:
            raise ValueError('Invalid ARGO relocation record')
    offsets = sectors(image)
    raw = bytearray(b''.join(bytes(v^255 for v in image[offsets[i]:offsets[i]+256])
                            for i in range(2560)))
    if raw[1:18] != b'IPLPROSys Loader\r':
        raise ValueError('SYSLOADER signature is missing')
    config = 25*256
    if raw[config+3:config+15] != b'algo manager':
        raise ValueError('Unsupported SYSLOADER configuration')
    slots = [bytes(raw[config+20+i*18:config+38+i*18]) for i in range(10)]
    name = ARGO_NAME.encode('ascii')
    if any(s[1:18].rstrip(b'\r') == name for s in slots):
        raise ValueError(f'{ARGO_NAME} is already registered')
    if slots[-1][0]:
        raise ValueError('No free ARGO slot; the last slot must be empty')
    bm = bytearray(raw[15*256:16*256])
    first = bm[1]
    used, total = struct.unpack_from('<HH', bm, 2)
    if m25_only:
        # The supplied original disk has only 5.5KiB free. The optional
        # M25-only COPY omits its unused S25 interpreter (36KiB).
        for slot in range(64):
            p = 4096+slot*32
            e = raw[p:p+32]
            if e[0] == 1 and e[1:18].split(b'\r')[0] == b'BASIC-S25(6Z003)':
                size = struct.unpack_from('<H', e, 20)[0]
                sector = struct.unpack_from('<H', e, 30)[0]
                count = (size+511)//512
                if sector%2 or sector//2 < first:
                    raise ValueError('Unsupported S25 allocation')
                for block in range(sector//2,sector//2+count):
                    bit = block-first
                    bm[6+bit//8] &= ~(1 << (bit%8))
                used -= count
                raw[p] = 0x81
                break
        else:
            raise ValueError('Expected S25 interpreter was not found')
    if raw[0] != 1 or bm[0] != 1 or bm[255] != 1:
        raise ValueError('Unsupported system-disk bitmap')
    used += insert_object(raw, bm, first, total, ARGO_NAME, argo, 0)
    if call_binary is not None:
        if not 0 < len(call_binary) <= 0x3000:
            raise ValueError('Invalid D000h CALL binary size')
        used += insert_object(raw, bm, first, total, TOOL_NAME, call_binary, 0xD000)
    struct.pack_into('<H', bm, 2, used)
    raw[15*256:16*256] = bm
    if filer_only:
        slots = [bytes([s[0]&0x7F])+s[1:] for s in slots]
    new = [bytes([0xC0])+name.ljust(17,b'\r')]+slots[:9]
    raw[config+20:config+200] = b''.join(new)
    result = bytearray(image)
    for i, pos in offsets.items():
        result[pos:pos+256] = bytes(v^255 for v in raw[i*256:(i+1)*256])
    return bytes(result)


def insert_object(raw, bitmap, first, total, name, payload, address):
    directory_slot = None
    encoded = name.encode('ascii')
    for p in range(4096, 6144, 32):
        e = raw[p:p+32]
        if e[0] in (0, 0x81) and directory_slot is None:
            directory_slot = p
        if 0 < e[0] < 16 and e[1:18].split(b'\r')[0] == encoded:
            raise ValueError(f'File already exists: {name}')
    if directory_slot is None:
        raise ValueError('Root directory is full')
    count = (len(payload)+511)//512
    run = 0
    for bit in range(total-first):
        run = 0 if bitmap[6+bit//8] & (1 << (bit%8)) else run+1
        if run == count:
            break
    else:
        raise ValueError(f'No contiguous free space for {name}')
    start_bit = bit-count+1
    for i in range(start_bit, bit+1):
        bitmap[6+i//8] |= 1 << (i%8)
    start = first+start_bit
    raw[start*512:(start+count)*512] = payload.ljust(count*512, b'\0')
    raw[directory_slot:directory_slot+32] = entry(
        name, 1, len(payload), start*2, address, address, protected=True)
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('system_disk', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--argo', type=Path, default=Path('build')/f'{ARGO_NAME}.ARGO')
    parser.add_argument('--call', type=Path, help='Include a D000h TwinFiler M25 CALL binary')
    parser.add_argument('--m25-only', action='store_true',
                        help='Omit BASIC-S25 from the output copy to free 36KiB')
    parser.add_argument('--filer-only', action='store_true',
                        help='Disable other ARGO functions at boot, retaining their files')
    args = parser.parse_args()
    if args.output.exists() or args.output.resolve() == args.system_disk.resolve():
        parser.error('Output must be a new path; input and existing images are never overwritten')
    args.output.write_bytes(install(args.system_disk.read_bytes(),args.argo.read_bytes(),args.m25_only,args.filer_only,
                                    call_binary=args.call.read_bytes() if args.call else None))
    print(f'Created {args.output}; {ARGO_NAME} is slot 1 (existing slots shift by one)')


if __name__ == '__main__':
    main()
