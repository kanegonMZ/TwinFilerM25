"""Build with the supplied z80as and package a fresh BASIC-M25 data disk.

No input disk image is modified. Python standard library only.
"""
from __future__ import annotations

import datetime as dt
import argparse
from pathlib import Path
import struct
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
TOOL_NAME = "TwinFiler M25"
ARGO_NAME = "algo TwinFiler"


def pack_date(value: dt.datetime) -> bytes:
    y = value.year % 100
    digits = [y // 10, y % 10, value.month // 10, value.month % 10,
              value.day // 10, value.day % 10, value.hour // 10,
              value.hour % 10, value.minute // 10, value.minute % 10]
    widths = [4, 4, 1, 4, 2, 4, 2, 4, 3, 4]
    bits = 0
    for digit, width in zip(digits, widths):
        bits = (bits << width) | digit
    return bits.to_bytes(4, "big")


def entry(name: str, mode: int, size: int, sector: int,
          load: int = 0, execute: int = 0, protected: bool = False) -> bytearray:
    raw_name = name.encode("cp932")
    if not 1 <= len(raw_name) <= 16:
        raise ValueError("MZ filename must be 1..16 bytes")
    result = bytearray(32)
    result[0] = mode
    result[1:1 + len(raw_name)] = raw_name
    result[1 + len(raw_name)] = 13
    result[18] = (0x80 if mode == 15 else 0) | int(protected)
    struct.pack_into("<HHH", result, 20, size, load, execute)
    # Fixed timestamp makes the generated fixtures reproducible.
    result[26:30] = pack_date(dt.datetime(2026, 11, 5, 9, 30))
    struct.pack_into("<H", result, 30, sector)
    return result


class Disk:
    def __init__(self) -> None:
        self.raw = bytearray([0xBF]) * (2560 * 256)
        self.raw[:48 * 256] = bytes(48 * 256)
        self.raw[0] = 4  # MZ-2500 standard-format data disk.
        self.raw[16 * 256] = 0x80  # reserved SWAP entry
        self.used = 24
        self.next_slot = {16: 1}

    def allocate(self, byte_count: int) -> int:
        blocks = max(1, (byte_count + 511) // 512)
        start = self.used * 2
        self.used += blocks
        if self.used > 1280:
            raise ValueError("Disk full")
        self.raw[start * 256:(start + blocks * 2) * 256] = bytes(blocks * 512)
        return start

    def insert(self, directory: int, value: bytes) -> None:
        slot = self.next_slot[directory]
        if slot == 64:
            raise ValueError("Directory full")
        p = directory * 256 + slot * 32
        self.raw[p:p + 32] = value
        self.next_slot[directory] += 1

    def add(self, name: str, payload: bytes, mode: int = 1, directory: int = 16,
            load: int = 0, execute: int = 0, protected: bool = False) -> bytes:
        if mode in (1, 2):
            sector = self.allocate(len(payload))
            self.raw[sector * 256:sector * 256 + len(payload)] = payload
            size = len(payload)
        elif mode == 3:
            count = max(1, (len(payload) + 253) // 254)
            sector = self.allocate(count * 256)
            for i in range(count):
                part = payload[i * 254:(i + 1) * 254]
                p = (sector + i) * 256
                self.raw[p:p + len(part)] = part
                struct.pack_into("<H", self.raw, p + 254,
                                 sector + i + 1 if i + 1 < count else 0)
            size = len(payload)
        elif mode == 4:
            if len(payload) % 32:
                raise ValueError("BRD fixture length must be a multiple of 32")
            sector = self.allocate(256)
            for i in range((len(payload) + 4095) // 4096):
                block = self.allocate(4096)
                struct.pack_into("<H", self.raw, sector * 256 + i * 2, block)
                part = payload[i * 4096:(i + 1) * 4096]
                self.raw[block * 256:block * 256 + len(part)] = part
            size = len(payload) // 32
        else:
            raise ValueError(mode)
        value = entry(name, mode, size, sector, load, execute, protected)
        self.insert(directory, value)
        return value

    def mkdir(self, name: str, parent: int = 16) -> int:
        sector = self.allocate(2048)
        self.raw[sector * 256] = 0x80
        self.raw[sector * 256 + 32:sector * 256 + 64] = entry(".", 15, 2048, sector)
        self.raw[sector * 256 + 64:sector * 256 + 96] = entry("..", 15, 2048, parent)
        self.next_slot[sector] = 3
        self.insert(parent, entry(name, 15, 2048, sector))
        return sector

    def finish(self) -> bytes:
        bitmap = bytearray(256)
        bitmap[0] = 1
        bitmap[1] = 24
        struct.pack_into("<HH", bitmap, 2, self.used, 1280)
        bitmap[255] = 1  # two 256-byte sectors per allocation block
        for i in range(self.used):
            bitmap[6 + i // 8] |= 1 << (i % 8)
        self.raw[15 * 256:16 * 256] = bitmap
        return bytes(self.raw)


def d88(raw: bytes, name: str) -> bytes:
    result = bytearray(0x2B0)
    result[:len(name)] = name.encode("ascii")
    result[0x1B] = 0x10  # 2DD
    for track in range(160):
        struct.pack_into("<I", result, 0x20 + track * 4, len(result))
        for sector in range(16):
            result += struct.pack("<BBBBHBBBBHHH", track // 2, track % 2,
                                  sector + 1, 1, 16, 0, 0, 0, 0, 0, 0, 256)
            # The MZ-2500 FD interface complements the FDC data bus and
            # reverses the physical head selection. IOCS logical sector 0
            # is C=0,H=1,R=1, not C=0,H=0,R=1. D88 stores FDC-visible data.
            p = ((track ^ 1) * 16 + sector) * 256
            result += bytes(value ^ 0xFF for value in raw[p:p + 256])
    struct.pack_into("<I", result, 0x1C, len(result))
    return bytes(result)


LAUNCHER = (
    '10 CLEAR &HD000\r\n'
    '20 ON ERROR GOTO 100\r\n'
    '25 F=0\r\n'
    f'30 BLOAD "2:{TOOL_NAME}"\r\n'
    '35 F=1\r\n'
    '40 CALL &HD000\r\n'
    '50 END\r\n'
    '100 E=ERR\r\n'
    '110 ON ERROR GOTO 0\r\n'
    '120 IF F THEN CALL &HD003\r\n'
    '130 PRINT "IOCSエラー";E\r\n'
    '140 PRINT "中断時は~Fxxxx / ~Bxxxxを確認してください"\r\n'
    '150 END\r\n'
).replace('\r\n', '\r').encode("cp932")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test-disks', action='store_true',
                        help='Also generate the synthetic FD2 and FD3 test disks')
    args = parser.parse_args()
    from messages import write_asm_messages
    write_asm_messages()
    BUILD.mkdir(exist_ok=True)
    assembler = ROOT / "参考/z80as/z80as.exe"
    result = subprocess.run([str(assembler), "-l", "-x", "-o", str(BUILD / "MZFILER.bin"),
                             "src/filer.asm"], cwd=ROOT, capture_output=True)
    log = (result.stdout + result.stderr).decode("cp932", errors="replace")
    if log:
        print(log)
    result.check_returncode()
    payload = (BUILD / "MZFILER.bin").read_bytes()
    labels = {n: int(v, 16) for n, v in re.findall(
        r"^(\S+)\s+EQU\s+0([0-9A-F]+)H", (BUILD / "MZFILER.lst").read_text(), re.M)}
    origin = labels['load_entry']
    assert origin == 0xD000 and len(payload) == labels['code_end']-origin
    assert payload[labels['start']-origin:labels['start']-origin+4] == b"\xf5\xc5\xd5\xe5"
    assert labels['work_area'] == labels['code_end']
    assert labels['data_end'] <= 0x10000
    assert labels['LEFTDIR'] == 0xA000 and labels['work_buffer_end'] <= 0xC000
    assert labels['DATA'] == 0x8000 and labels['COPYBUF'] == 8192
    assert labels['DATA']+labels['COPYBUF'] == 0xA000
    obj = entry(TOOL_NAME, 1, len(payload), 0, origin, origin)
    header = obj + bytes(128 - 32)
    (BUILD / "MZFILER.mzt").write_bytes(header + payload)
    (BUILD / f"{TOOL_NAME}.bin").write_bytes(payload)
    (BUILD / f"{TOOL_NAME}.mzt").write_bytes(header+payload)
    (BUILD / "RUNFILER.bas").write_bytes(LAUNCHER)
    print(f"Built {len(payload)} bytes, load/execute D000h")
    if args.test_disks:
        write_test_disks(payload, origin)


def write_test_disks(payload, origin):
    disk = Disk()
    disk.add(TOOL_NAME, payload, load=origin, execute=origin)
    # Keep the CR-only BASIC source as a host reference; start with
    # direct commands instead of packaging an ASCII launcher on disk.
    folder = disk.mkdir("TEST")
    disk.add("OBJECT", bytes(range(256)) * 21, directory=folder,
             load=0x9000, execute=0x9123)
    disk.add("日本語ソ", b"Japanese filename / Shift-JIS test\r\n", 3, folder)
    disk.add("BINARY", bytes(range(256)) * 5 + b"\x00\x1a\r\n", 3, folder)
    disk.add("RANDOM", bytes(range(256)) * 273 + bytes(128), 4, folder)
    child = disk.mkdir("CHILD", folder)
    disk.add("LOCKED", b"protected test\r\n", 3, child, protected=True)
    (BUILD / "FILER.d88").write_bytes(d88(disk.finish(), TOOL_NAME))
    (BUILD / "TEST-RIGHT.d88").write_bytes(d88(Disk().finish(), "FILER TARGET"))
    print(f"Created {BUILD / 'FILER.d88'} and {BUILD / 'TEST-RIGHT.d88'}")


if __name__ == "__main__":
    main()
