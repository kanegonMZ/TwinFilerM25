"""Execute the assembled Z80, with an independent in-memory IOCS boundary.

This checks the program, not a Python reimplementation of its control flow.
It does not replace testing the real BASIC-M25 IOCS in Emuz-2500.
Install test dependency: python -m pip install z80==1.2.0
"""
from __future__ import annotations

from collections import deque
import datetime as dt
from pathlib import Path
import random
import os
import re
import struct
import sys
import unittest
import json

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = Path(os.environ.get('MZFILER_BUILD', str(ROOT / 'build')))
sys.path.insert(0, str(ROOT / "tmp/testdeps"))
sys.path.insert(0, str(ROOT / "tools"))
import z80
from build import Disk, entry, pack_date


class NonLocalIOCS(Exception):
    """IOCS dispatches an error via 059Eh instead of returning."""


class Machine:
    def __init__(self):
        self.cpu = z80.Z80Machine()
        self.mem = self.cpu.memory
        self.labels = {n: int(v, 16) for n, v in re.findall(
            r"^(\S+)\s+EQU\s+0([0-9A-F]+)H", (ARTIFACTS / "MZFILER.lst").read_text(), re.M)}
        binary = (ARTIFACTS / "MZFILER.bin").read_bytes()
        origin = self.labels['load_entry']
        self.mem[origin:origin + len(binary)] = binary
        self.mem[self.labels['work_area']:self.labels['data_end']] = bytes([0xA5]) * (self.labels['data_end']-self.labels['work_area'])
        self.cpu.sp = 0x1FE0
        self.cpu.pc = origin
        self.cpu.set_breakpoint(self.labels['start'])
        for _ in range(200):
            self.cpu.ticks_to_stop = 100_000
            self.cpu.run()
            if self.cpu.pc == self.labels['start']:
                break
        assert self.cpu.pc == self.labels['start'], 'Work initializer did not reach runtime code'
        assert self.cpu.sp == 0x1FE0, 'Loader changed the BASIC stack'
        self.cpu.clear_breakpoint(self.labels['start'])
        self.cpu.set_breakpoint(0x18)
        self.cpu.set_breakpoint(0x200)
        self.mem[0x85B:0x85F] = struct.pack("<HH", 0x1111, 0x2222)
        self.io = None
        self.blocks = {0x38: bytes(8192)}
        self.mem[0x560:0x563] = bytes([0x40,0x40,0x40])
        self.mem[0x5E8:0x5EA] = bytes([79,24])
        self.mem[0x5E6:0x5E8] = bytes([79,24])
        self.cpu.set_breakpoint(self.at('screen_block_copy'))

    def at(self, name):
        return self.labels[name]

    def put(self, name, data):
        p = self.at(name) if isinstance(name, str) else name
        self.mem[p:p + len(data)] = data

    def string(self, name):
        p = self.at(name) if isinstance(name, str) else name
        return bytes(self.mem[p:p + 256]).split(b"\0", 1)[0]

    def cstr(self, name, value):
        self.put(name, value.encode("cp932") + b"\0")

    def run(self, routine, max_ticks=200_000_000, stop=None, **regs):
        c = self.cpu
        c.sp = regs.pop('sp', 0x1FE0)
        self.mem[c.sp:c.sp + 2] = b"\x00\x02"
        c.pc = self.at(routine)
        if stop:
            c.set_breakpoint(self.at(stop))
        for name, value in regs.items():
            setattr(c, name, value)
        remaining = max_ticks
        while remaining > 0:
            c.ticks_to_stop = min(100_000, remaining)
            before_ticks = c.ticks_to_stop
            c.run()
            remaining -= max(1, before_ticks - c.ticks_to_stop)
            if c.pc == 0x200 or (stop and c.pc == self.at(stop)):
                if stop:
                    c.clear_breakpoint(self.at(stop))
                return
            if c.pc == self.at('screen_block_copy'):
                self.blocks[c.c] = self.blocks.get(c.b, bytes(8192))
                c.pc = int.from_bytes(self.mem[c.sp:c.sp+2], 'little')
                c.sp += 2
                continue
            if c.pc == 0x18:
                ret = int.from_bytes(self.mem[c.sp:c.sp + 2], "little")
                c.sp += 2
                service = self.mem[ret]
                if not self.io:
                    raise AssertionError(f"Unexpected SVC {service:02x}")
                try:
                    self.io(service)
                    c.pc = ret + 1
                except NonLocalIOCS as failure:
                    c.a = failure.args[0]
                    c.sp -= 12  # interrupted firmware frames are not unwound
                    c.pc = getattr(self, 'error_dispatch',
                                   int.from_bytes(self.mem[0x59E:0x5A0], 'little'))
        raise AssertionError(f"CPU timeout at {c.pc:04x}, routine={routine}")


class IOCS:
    def __init__(self, m):
        self.m = m
        self.c = m.cpu
        self.disks = {"FD1": Disk(), "FD2": Disk()}
        self.device = "FD1"
        self.directory = 16
        self.parsed = "FD1:/"
        self.units = {}
        self.unit = 0
        self.current_path = "FD1:/"
        self.inputs = deque()
        self.input_defaults = []
        self.cursor = [0, 0]
        self.screen = {}
        self.colors = {}
        self.answers = deque()
        self.calls = []
        self.writes = []
        m.io = self

    def entries(self, device=None, directory=None):
        disk = self.disks[device or self.device]
        directory = self.directory if directory is None else directory
        return [(directory * 256 + i * 32,
                 bytes(disk.raw[directory * 256 + i * 32:directory * 256 + (i + 1) * 32]))
                for i in range(64)]

    @staticmethod
    def name(value):
        return value[1:18].split(b"\r", 1)[0].decode("cp932")

    def lookup(self, path):
        dev, tail = path.split(":", 1)
        dev = dev.upper()
        if len(dev) == 1:
            dev = "FD" + dev
        parts = [x for x in tail.split("/") if x]
        directory = 16
        for i, name in enumerate(parts):
            found = next(((p, e) for p, e in self.entries(dev, directory)
                          if 0 < e[0] < 16 and self.name(e) == name), None)
            if not found:
                if i != len(parts) - 1:
                    raise AssertionError(f"No parent: {path}")
                return dev, directory, name, None
            if i == len(parts) - 1 and not tail.endswith("/"):
                return dev, directory, name, found
            if found[1][0] != 15:
                raise AssertionError(f"Not a directory: {path}")
            directory = int.from_bytes(found[1][30:32], "little")
        return dev, directory, "", None

    def new_entry(self, dev, directory, value):
        disk = self.disks[dev]
        p = next(p for p, e in self.entries(dev, directory) if e[0] == 0)
        disk.raw[p:p + 32] = value
        # Keep build.Disk's allocator informed for fixture helpers.
        disk.next_slot[directory] = max(disk.next_slot.get(directory, 1),
                                         (p - directory * 256) // 32 + 1)
        return p

    def payload(self, path):
        dev, _, _, found = self.lookup(path)
        if not found:
            raise AssertionError(f"Not found: {path}")
        e = found[1]
        raw = self.disks[dev].raw
        size = int.from_bytes(e[20:22], "little")
        sector = int.from_bytes(e[30:32], "little")
        if e[0] in (1, 2):
            return bytes(raw[sector * 256:sector * 256 + size])
        if e[0] == 3:
            result = bytearray()
            visited = set()
            while sector:
                if sector in visited:
                    raise AssertionError("BSD chain cycle")
                visited.add(sector)
                result += raw[sector * 256:sector * 256 + 254]
                sector = int.from_bytes(raw[sector * 256 + 254:sector * 256 + 256], "little")
            return bytes(result[:size])
        if e[0] == 4:
            result = bytearray()
            for i in range((size * 32 + 4095) // 4096):
                block = int.from_bytes(raw[sector * 256 + i * 2:sector * 256 + i * 2 + 2], "little")
                result += raw[block * 256:block * 256 + 4096]
            return bytes(result[:size * 32])
        raise AssertionError(e[0])

    def flags(self, zero=False, carry=False):
        self.c.af = (self.c.a << 8) | (0x40 if zero else 0) | int(carry)

    def __call__(self, svc):
        c, mem = self.c, self.m.mem
        self.calls.append(svc)
        if svc == 0x2A:
            value = self.current_path.encode('cp932')
            self.m.put(0xA01, value+b'\0')
            c.de, c.b = 0xA01, len(value)
            c.hl = 0xBAD3
        elif svc == 0x0C:
            default = self.screen.get(24, b'').decode('cp932')
            self.input_defaults.append(default)
            value = self.inputs.popleft() if self.inputs else default
            if value is None:
                self.flags(carry=True)
            else:
                self.m.put(0xA01, value.encode('cp932')+b'\r')
                c.de = 0xA01
                self.flags()
        elif svc in (0x2C, 0x2D, 0x7B):
            self.parsed = bytes(mem[c.de:c.de + c.b]).decode("cp932")
            if svc == 0x2C:
                tail = self.parsed.split('/')[-1].split(':')[-1].encode('cp932') + b'\0'
                mem[0xA01:0xA01+len(tail)] = tail
                _, directory, _, _ = self.lookup(self.parsed)
                mem[0x800:0x820] = entry('.', 15, 2048, directory, protected=True)
            if svc == 0x2D:
                _, _, name, found = self.lookup(self.parsed)
                # DEVFN traverses directories and can leave DIR mode in
                # MLMD. OPEN does not infer a new file's type from D.
                mem[0x800:0x820] = found[1] if found else bytes([15]) + bytes(31)
                encoded = name.encode("cp932") + b"\r"
                mem[0x801:0x801 + len(encoded)] = encoded
        elif svc == 0x3A:
            path = self.parsed
            if path.endswith(":"):
                path += "/"
            self.device, self.directory, _, found = self.lookup(path)
            if found:
                assert found[1][0] == 15, 'CHDIR requires a directory'
                self.directory = int.from_bytes(found[1][30:32],'little')
        elif svc == 0x39:
            entries = [e for _, e in self.entries() if e[0]]
            entries.sort(key=lambda e: e[1:18])
            mem[0x1000:0x1800] = b"".join(entries).ljust(2048, b"\0")
        elif svc == 0x42:
            if c.a == 0:
                c.de = 512
                self.flags()
            else:
                assert ((self.m.at('load_entry') <= c.hl and c.hl+c.de <= self.m.at('data_end')) or (0xA000 <= c.hl and c.hl+c.de <= 0xC000) or (self.m.at('DATA') <= c.hl and c.hl+c.de <= self.m.at('DATA')+self.m.at('COPYBUF') and mem[self.m.at('copy_buffer_mapped')] and mem[0x57C] == mem[self.m.at('copy_buffer_block')])), 'I/O buffer outside owned RAM'
                raw = self.disks[self.device].raw
                p = c.bc * 256
                if c.a == 1:
                    mem[c.hl:c.hl + c.de] = raw[p:p + c.de]
                elif c.a == 2:
                    raw[p:p + c.de] = mem[c.hl:c.hl + c.de]
                else:
                    raise AssertionError(c.a)
        elif svc == 0x7C:
            assert ((self.m.at('load_entry') <= c.hl and c.hl+c.de <= self.m.at('data_end')) or (0xA000 <= c.hl and c.hl+c.de <= 0xC000) or (self.m.at('DATA') <= c.hl and c.hl+c.de <= self.m.at('DATA')+self.m.at('COPYBUF') and mem[self.m.at('copy_buffer_mapped')] and mem[0x57C] == mem[self.m.at('copy_buffer_block')])), 'I/O buffer outside owned RAM'
            raw = self.disks[self.device].raw
            p = c.bc * 256
            if c.ix == 0x1111:
                mem[c.hl:c.hl + c.de] = raw[p:p + c.de]
            elif c.ix == 0x2222:
                self.writes.append((self.device, p, c.de))
                raw[p:p + c.de] = mem[c.hl:c.hl + c.de]
            else:
                raise AssertionError(f"Invalid driver address {c.ix:04x}")
            self.flags()
        elif svc == 0x2F:
            _, _, _, found = self.lookup(self.parsed)
            assert found
            assert self.name(bytes(mem[0x800:0x820])) == self.parsed.split('/')[-1], 'LOPEN requires DEVFN header'
            mem[0x800:0x820] = found[1]
        elif svc == 0x31:
            assert c.a == 0, "SAVEF create-only"
            dev, directory, name, found = self.lookup(self.parsed)
            assert not found
            value = bytearray(mem[0x800:0x820])
            start = self.disks[dev].allocate(int.from_bytes(value[20:22], "little"))
            value[30:32] = start.to_bytes(2, "little")
            self.new_entry(dev, directory, value)
            mem[0x81E:0x820] = value[30:32]
        elif svc == 0x33:
            dev, directory, name, found = self.lookup(self.parsed)
            if c.d == 1:
                assert found
                self.units[c.a] = dict(dev=dev, mode="r", payload=self.payload(self.parsed), offset=0)
            elif c.d in (2, 4):
                mode = found[1][0] if found else mem[0x800]
                data = self.payload(self.parsed) if found else b""
                self.units[c.a] = dict(dev=dev, mode="w" if not found or c.d == 2 else "r",
                                      payload=bytearray(data), offset=0, directory=directory,
                                      name=name, kind=mode)
            else:
                raise AssertionError(c.d)
            self.unit = c.a
        elif svc == 0x2E:
            self.unit = c.a
            self.flags(carry=c.a not in self.units)
        elif svc == 0x27:
            u = self.units[self.unit]
            if u["offset"] == len(u["payload"]):
                self.flags(carry=True)
            else:
                c.a = u["payload"][u["offset"]]
                u["offset"] += 1
                self.flags()
        elif svc == 0x26:
            self.units[self.unit]["payload"].append(c.a)
        elif svc == 0x37:
            self.units[self.unit]["payload"].extend(mem[c.de:c.de+c.b])
        elif svc == 0x40:
            assert ((self.m.at('load_entry') <= c.hl and c.hl+c.de <= self.m.at('data_end')) or (0xA000 <= c.hl and c.hl+c.de <= 0xC000) or (self.m.at('DATA') <= c.hl and c.hl+c.de <= self.m.at('DATA')+self.m.at('COPYBUF') and mem[self.m.at('copy_buffer_mapped')] and mem[0x57C] == mem[self.m.at('copy_buffer_block')])), 'I/O buffer outside owned RAM'
            u = self.units[self.unit]
            p = c.bc * 256
            if c.a == 5:
                assert p + c.de <= len(u["payload"]), 'BRD bulk read extends past EOF'
                mem[c.hl:c.hl + c.de] = bytes(u["payload"][p:p + c.de]).ljust(c.de, b"\0")
            elif c.a == 6:
                if len(u["payload"]) < p + c.de:
                    u["payload"] += bytes(p + c.de - len(u["payload"]))
                u["payload"][p:p + c.de] = mem[c.hl:c.hl + c.de]
            else:
                raise AssertionError(c.a)
        elif svc == 0x38:
            u = self.units.pop(c.a)
            if u["mode"] == "w" and c.b:
                if u["kind"] == 4:
                    assert (self.device, self.directory) == (u["dev"], u["directory"]), 'BRD CLOSE needs destination directory'
                self.disks[u["dev"]].add(u["name"], bytes(u["payload"]),
                                        u["kind"], u["directory"])
        elif svc == 0x3E:
            dev, _, _, found = self.lookup(self.parsed)
            assert found
            assert self.name(bytes(mem[0x800:0x820])) == self.parsed.split('/')[-1], 'RENAM requires DEVFN header'
            new_name = bytes(mem[c.de:c.de + c.b]) + b"\r"
            self.disks[dev].raw[found[0] + 1:found[0] + 18] = new_name.ljust(17, b"\0")
        elif svc == 0x3D:
            dev, parent, _, found = self.lookup(self.parsed)
            assert found
            assert self.name(bytes(mem[0x800:0x820])) == self.parsed.split('/')[-1], 'DELET requires DEVFN header'
            if found[1][0] == 15:
                assert (self.device,self.directory)==(dev,parent), 'RMDIR requires its parent current'
                assert c.af & 1, 'RMDIR requires carry set'
                directory = int.from_bytes(found[1][30:32], "little")
                assert not [e for _, e in self.entries(dev, directory)
                            if 0 < e[0] < 16 and self.name(e) not in (".", "..")], "directory not empty"
            self.disks[dev].raw[found[0]] = 0
        elif svc == 0x3F:
            dev, _, _, found = self.lookup(self.parsed)
            assert found
            assert self.name(bytes(mem[0x800:0x820])) == self.parsed.split('/')[-1], 'LOCK requires DEVFN header'
            p = found[0] + 18
            self.disks[dev].raw[p] = (self.disks[dev].raw[p] & 0xFE) | c.a
        elif svc == 0x2B:
            dev, directory, name, found = self.lookup(self.parsed)
            assert not found
            disk = self.disks[dev]
            start = disk.mkdir(name, directory) * 256
            # Actual MKDIR uses '.', '..', SWAP, whereas the synthetic
            # source disk uses SWAP, '.', '..'. Exercise both layouts.
            swap, dot, parent = [bytes(disk.raw[start+i*32:start+(i+1)*32]) for i in range(3)]
            disk.raw[start:start+96] = dot + parent + swap
        elif svc == 0x0D:
            if c.a & 1:
                c.b = self.answers.popleft() if self.answers else ord("Y")
                self.flags()
            else:
                self.flags(zero=True)
        elif svc == 0x6F:
            self.cursor[:] = [c.l, c.h]
            mem[0x5E2:0x5E4] = bytes([c.l, c.h])
        elif svc == 0x65:
            text = self.m.string(c.de)
            self.colors[tuple(self.cursor)] = mem[0x5F4]
            x, y = self.cursor
            row = self.screen.get(y, b'').ljust(x, b' ')
            self.screen[y] = row[:x]+text+row[x+len(text):]
            self.cursor[0] += len(text)
        elif svc == 0x03:
            if c.a == 5:
                x, y = self.cursor
                self.screen[y] = self.screen.get(y, b'')[:x]
        elif svc == 0x70:
            if c.a & 3 == 2:
                for y in range(c.h, c.h+c.d):
                    row = self.screen.get(y, b'').ljust(c.l+c.e, b' ')
                    self.screen[y] = row[:c.l]+b' '*c.e+row[c.l+c.e:]
            else:
                self.screen.clear()
        elif svc == 0x6C:
            width = 40 if c.a & 1 else 80
            height = 12 if c.a & 4 else 20 if c.a & 2 else 25
            mem[0x5E8:0x5EA] = bytes([width-1, height-1])
            mem[0x5E4:0x5E8] = bytes([0,0,width-1,height-1])
        elif svc == 0x6D:
            assert not (mem[0x5ED] & 1 and (c.h or c.l)), 'Smooth TWARE requires origin 0'
            mem[0x5E4:0x5E8] = bytes([c.l,c.h,c.l+c.e-1,c.h+c.d-1])
        elif svc == 0x66:
            if c.c == 1:
                mem[0x60D] = c.a
            elif c.c == 2:
                mem[0x5D3] = c.a
        elif svc in (0x6B, 0x64, 0x20):
            pass
        else:
            raise AssertionError(f"Unhandled SVC {svc:02x}")
        # Respect documented destroyed-register sets instead of assuming
        # IOCS happens to preserve the caller's working registers.
        if svc in (0x2C, 0x2D, 0x2F, 0x31, 0x39, 0x40, 0x7B, 0x7C,
                   0x64, 0x66, 0x6B, 0x6F, 0x70):
            c.bc, c.de, c.hl = 0xBAD1, 0xBAD2, 0xBAD3
        c.ix, c.iy = 0xBAD4, 0xBAD5
        if svc == 0x2C:
            c.hl = 0xA01  # Documented DEVNM output, not a destroyed register.


class MachineTests(unittest.TestCase):
    def test_japanese_messages_encode_and_fit_their_display_regions(self):
        m=Machine()
        catalog=json.loads((ROOT/'src/messages.json').read_text('utf-8'))
        for label,spec in catalog.items():
            raw=spec['text'].encode('cp932')
            start=m.at(label)
            self.assertEqual(bytes(m.mem[start:start+len(raw)]),raw,label)
            self.assertLessEqual(len(raw),spec.get('max_bytes',78),label)
            if spec.get('terminate',True):
                self.assertEqual(m.mem[start+len(raw)],0,label)
        self.assertLessEqual(len(m.string('io_error_message')),78)
        self.assertLessEqual(len(m.string('io_panel_message')),39)
        self.assertIn(b'TwinFiler M25',m.string('key_help2'))

    def setup_transfer(self):
        m = Machine()
        io = IOCS(m)
        m.cstr('panel_left', 'FD1:/')
        m.cstr('panel_right', 'FD2:/')
        m.put('ui_sp', (0x1FE0).to_bytes(2, 'little'))
        return m, io

    def test_start_uses_current_directory_for_both_panes(self):
        m = Machine()
        io = IOCS(m)
        folder = io.disks['FD1'].mkdir('日本語')
        io.disks['FD1'].add('HERE', b'current', 3, folder)
        io.current_path = 'FD1:日本語'
        del io.disks['FD2']  # startup must not touch a fixed second drive
        m.run('start', stop='event_loop')
        self.assertEqual(m.string('panel_left'), 'FD1:/日本語/'.encode('cp932'))
        self.assertEqual(m.string('panel_right'), m.string('panel_left'))
        self.assertEqual(m.mem[m.at('panel_left')+256], 1)
        self.assertEqual(m.mem[m.at('panel_right')+256], 1)
        self.assertIn(b'TwinFiler M25 v0.4',io.screen[24])

    def test_escape_prints_selected_filename_after_cleanup(self):
        for key, name in [(0x9580,'FD1:/画像/画像ソ'),(0x9584,'画像ソ')]:
            with self.subTest(key=key):
                m, io = self.setup_transfer()
                d = io.disks['FD1'].mkdir('画像')
                io.disks['FD1'].add('画像ソ', b'data', 3, d)
                io.current_path = 'FD1:画像'
                m.run('start',stop='event_loop')
                observed = []

                def display(svc):
                    if svc == 0x65 and m.string(m.cpu.de) == name.encode('cp932'):
                        observed.append((m.mem[m.at('screen_owned')],m.mem[m.at('work_buffer_owned')]))
                    io(svc)

                m.io = display
                m.run('dispatch_key',bc=key)
                self.assertEqual(observed, [(0,0)])
                self.assertEqual(m.string('exit_name'), b'')

    def test_directory_navigation_repaints_only_the_changed_pane(self):
        m, io = self.setup_transfer()
        child = io.disks['FD1'].mkdir('A_LONG_DIRECTORY')
        io.disks['FD1'].add('CHILD', b'left', 3, child)
        io.disks['FD2'].add('RIGHT', b'right', 3)
        m.run('refresh_both')
        m.run('update_screen')
        before = {y: row[39:] for y, row in io.screen.items() if 1 <= y <= 22}
        paints = []

        def observe(svc):
            if svc == 0x65:
                paints.append(tuple(io.cursor))
            io(svc)

        m.io = observe
        for key, name in [(0x0D, b'CHILD'), (0x08, b'A_LONG_DIRECTORY')]:
            paints.clear()
            io.calls.clear()
            m.run('dispatch_key', stop='event_loop', bc=key << 8)
            m.run('update_screen')
            self.assertNotIn(0x70, io.calls)
            self.assertIn(name, io.screen[3][:39])
            self.assertFalse(any(x >= 39 and 1 <= y <= 22 for x,y in paints))
            self.assertEqual({y:io.screen[y][39:] for y in before}, before)
        self.assertEqual(io.screen[1][:39].rstrip(), b'FD1:/')

    def test_brd_information_decodes_headers_without_modifying_the_disk(self):
        def pack(x, y):
            return bytes((x >> 3, ((x & 7) << 5) | (y >> 8), y & 255))

        coords = pack(303, 275) + pack(337, 125)
        fixtures = [
            (0, b'graphic data 000' + struct.pack('<4HB', 8, 12, 256, 128, 0x10),
             'msg_gload', '256x128  X,Y=8,12  色数=16  画面=320x200'),
            (2, b'\xD9' + bytes(24) + coords, 'msg_compressed', '337x125  X,Y=303,275  色数=16  画面=640x400'),
            (3, b'\x21\xA5' + coords, 'msg_compressed', '337x125  X,Y=303,275  色数=256  画面=320x200'),
            (2, b'\xC0', 'msg_compressed', '640x400  X,Y=0,0  色数=4  画面=640x400'),
            (0, b'ordinary BRD', 'msg_brd', None),
        ]
        for flag, header, message, detail in fixtures:
            with self.subTest(flag=flag, message=message, detail=detail):
                m, io = self.setup_transfer()
                disk = io.disks['FD1']
                disk.add('IMAGE', header.ljust(32, b'\0'), 4)
                entry_offset, _ = io.lookup('FD1:/IMAGE')[3]
                disk.raw[entry_offset + 18] = flag
                m.run('refresh_both')
                m.run('update_screen')
                original = bytes(disk.raw)
                printed = []

                def observe(svc):
                    if svc == 0x65:
                        printed.append(m.string(m.cpu.de))
                    if svc == 0x70:
                        self.assertEqual((m.cpu.a,m.cpu.hl,m.cpu.de),(0x82,0x1700,0x0250))
                    io(svc)

                m.io = observe
                io.calls.clear()
                m.run('dispatch_key', stop='event_loop', bc=ord('I') << 8)
                m.run('update_screen')
                self.assertIn(m.string(message), printed)
                if detail:
                    self.assertIn(detail.encode('cp932'), printed)
                self.assertEqual(disk.raw, original)
                self.assertNotIn(0x0D, io.calls)

    def test_copy_asks_destination_directory_once_for_marked_items(self):
        m, io = self.setup_transfer()
        for name in ['A', 'B', '日本語ソ']:
            io.disks['FD1'].add(name, name.encode('cp932')*1200, 3)
        m.run('refresh_both')
        p = m.at('panel_left')
        m.mem[p+192:p+195] = b'\x01\x01\x01'
        io.disks['FD2'].mkdir('日本語ソ')
        io.inputs.extend(['FD2:/日本語ソ', 'unused'])
        m.run('command_copy', stop='event_loop')
        self.assertEqual(io.input_defaults, ['FD2:/'])
        self.assertEqual(list(io.inputs), ['unused'])
        self.assertEqual(m.string('panel_right'), b'FD2:/')
        self.assertEqual(io.payload('FD2:/日本語ソ/A'), b'A'*1200)
        self.assertEqual(io.payload('FD2:/日本語ソ/B'), b'B'*1200)
        self.assertEqual(io.payload('FD2:/日本語ソ/日本語ソ'), '日本語ソ'.encode('cp932')*1200)
        self.assertEqual(io.payload('FD1:/A'), b'A'*1200)
        self.assertEqual(m.mem[m.at('copy_name')], 0)
        self.assertFalse(io.screen[24].strip())

    def test_renamed_recursive_copy_and_move(self):
        for moving in (False, True):
            with self.subTest(moving=moving):
                m, io = self.setup_transfer()
                root = io.disks['FD1'].mkdir('TREE')
                sub = io.disks['FD1'].mkdir('CHILD', root)
                io.disks['FD1'].add('LOCKED', b'contents'*190, 3, sub, protected=True)
                m.run('refresh_both')
                io.inputs.append('RENAMED' if moving else 'FD2:/')
                before = io.lookup('FD1:/TREE/CHILD/LOCKED')[3][1]
                m.run('command_move' if moving else 'command_copy', stop='event_loop')
                self.assertEqual(io.input_defaults, ['TREE'] if moving else ['FD2:/'])
                destination = 'RENAMED' if moving else 'TREE'
                self.assertEqual(io.payload(f'FD2:/{destination}/CHILD/LOCKED'), b'contents'*190)
                after = io.lookup(f'FD2:/{destination}/CHILD/LOCKED')[3][1]
                self.assertEqual(after[18]&1, 1)
                self.assertEqual(before[20:30], after[20:30])
                self.assertEqual(io.lookup('FD1:/TREE')[3] is None, moving)

    def test_copy_destination_default_cancel_and_self_checks(self):
        for choice in ('default','cancel','self'):
            with self.subTest(choice=choice):
                m,io = self.setup_transfer()
                io.disks['FD1'].add('FILE', b'original',3)
                io.disks['FD2'].mkdir('TARGET')
                m.cstr('panel_right','FD2:/TARGET/')
                m.run('refresh_both')
                if choice=='cancel':io.inputs.append(None)
                if choice=='self':io.inputs.append('1:')
                m.run('command_copy',stop='event_loop')
                self.assertEqual(io.input_defaults,['FD2:/TARGET/'])
                self.assertEqual(io.payload('FD1:/FILE'),b'original')
                self.assertEqual(m.string('panel_right'),b'FD2:/TARGET/')
                if choice=='default':
                    self.assertEqual(io.payload('FD2:/TARGET/FILE'),b'original')
                else:
                    self.assertIsNone(io.lookup('FD2:/TARGET/FILE')[3])

    def test_cancelled_delete_clears_confirmation_before_next_key(self):
        m, io = self.setup_transfer()
        io.disks['FD1'].add('KEEP', b'data', 3)
        m.run('refresh_both')
        m.run('update_screen')
        top = io.screen[3]
        io.answers.append(ord('N'))
        m.run('command_delete', stop='event_loop')
        self.assertFalse(io.screen[24].strip())
        self.assertEqual(io.screen[3], top)
        m.run('event_loop', stop='event_read_key')
        self.assertFalse(io.screen[23].strip())
        self.assertFalse(io.screen[24].strip())
        self.assertEqual(io.payload('FD1:/KEEP'), b'data')

    def test_recursive_delete_confirms_top_level_and_uses_parent(self):
        m,io = self.setup_transfer()
        top=io.disks['FD1'].mkdir('TREE')
        child=io.disks['FD1'].mkdir('CHILD',top)
        io.disks['FD1'].add('ONE',b'one',3,child)
        m.run('refresh_both')
        questions=[]
        def inspect(svc):
            if svc==0x65:
                message=m.string(m.cpu.de)
                if message.startswith('配下も削除しますか?'.encode('cp932')):questions.append(message)
            io(svc)
        m.io=inspect
        m.run('command_delete',stop='event_loop')
        self.assertEqual(len(questions),1)
        self.assertIsNone(io.lookup('FD1:/TREE')[3])

    def test_move_keeps_skipped_items_and_nonempty_source_directory(self):
        m, io = self.setup_transfer()
        root = io.disks['FD1'].mkdir('TREE')
        io.disks['FD1'].add('A', b'moved', 3, root)
        io.disks['FD1'].add('B', b'skipped', 3, root, protected=True)
        m.run('refresh_both')
        io.answers.extend(map(ord, 'YS'))  # directory yes; protected B skip
        m.run('command_move', stop='event_loop')
        self.assertIsNotNone(io.lookup('FD1:/TREE')[3])
        self.assertIsNone(io.lookup('FD1:/TREE/A')[3])
        self.assertEqual(io.payload('FD1:/TREE/B'), b'skipped')
        self.assertEqual(io.payload('FD2:/TREE/A'), b'moved')
        self.assertIsNone(io.lookup('FD2:/TREE/B')[3])

    def test_move_skip_collision_and_cancel_name_leave_source(self):
        m, io = self.setup_transfer()
        for name in ['A', 'B']:
            io.disks['FD1'].add(name, name.encode(), 3)
        io.disks['FD2'].add('A', b'existing', 3)
        m.run('refresh_both')
        p = m.at('panel_left')
        m.mem[p+192:p+194] = b'\x01\x01'
        io.answers.append(ord('S'))
        m.run('command_move', stop='event_loop')
        self.assertEqual(io.payload('FD1:/A'), b'A')
        self.assertEqual(io.payload('FD2:/A'), b'existing')
        self.assertIsNone(io.lookup('FD1:/B')[3])
        self.assertEqual(io.payload('FD2:/B'), b'B')
        io.inputs.append(None)
        m.run('command_move', stop='event_loop')
        self.assertEqual(io.payload('FD1:/A'), b'A')
        self.assertEqual(io.payload('FD2:/A'), b'existing')

    def test_move_write_error_keeps_source(self):
        m, io = self.setup_transfer()
        io.disks['FD1'].add('FILE', b'original', 3)
        m.run('refresh_both')
        m.run('io_install')
        m.put('io_sp', (0x1FE0).to_bytes(2, 'little'))
        m.put('io_resume', m.at('io_operation_error').to_bytes(2, 'little'))
        m.put('screen_owned', b'\x01')
        def fail(svc):
            if svc == 0x37:
                raise NonLocalIOCS(0xA4)
            io(svc)
        m.io = fail
        m.run('command_move', stop='event_loop')
        self.assertEqual(io.payload('FD1:/FILE'), b'original')
        self.assertIsNone(io.lookup('FD2:/FILE')[3])
        self.assertEqual(m.mem[m.at('io_code')], 0xA4)

    def test_top_details_separator_help_and_progress(self):
        m, io = self.setup_transfer()
        io.disks['FD1'].add('FILE', b'hello', 3)
        m.run('refresh_both')
        events = []
        def display(svc):
            if svc == 0x65:
                events.append((tuple(io.cursor), m.string(m.cpu.de)))
            io(svc)
        m.io = display
        m.run('update_screen')
        self.assertTrue(io.screen[0].startswith(b'FILE'))
        self.assertNotIn(b'Filer 0.1', io.screen[0])
        self.assertEqual([xy for xy, v in events if v == b'|'], [(39,y) for y in range(1,23)])
        self.assertFalse(any(v.strip() for y,v in io.screen.items() if y>=24))
        self.assertLessEqual(len(m.string('key_help1')), 78)
        self.assertLessEqual(len(m.string('key_help2')), 78)
        m.run('command_help', stop='event_loop')
        self.assertIn('M:移動'.encode('cp932'), io.screen[23])
        self.assertIn('L:場所'.encode('cp932'), io.screen[23])
        self.assertEqual(m.mem[m.at('help_visible')], 1)
        m.cstr('src_file', 'FD1:/日本語ソ')
        m.put('operation', b'\x05')
        m.run('show_progress')
        self.assertTrue(io.screen[24].startswith('移動中   FD1:/日本語ソ'.encode('cp932')))
        # H occupies the two reserved rows without hiding list entries.
        self.assertEqual(m.mem[m.at('help_visible')], 0)

    def test_screen_snapshot_real_banked_copy_and_exact_restore(self):
        for smooth, width, height, klist in [(False,40,20,2), (False,80,12,1), (True,80,24,0)]:
            with self.subTest(smooth=smooth,width=width,height=height):
                m = Machine()
                io = IOCS(m)
                m.cpu.clear_breakpoint(m.at('screen_block_copy'))
                rng = random.Random(81)
                text = bytes(rng.randrange(256) for _ in range(8192))
                m.put(0x5E2, bytes([3,4,0 if smooth else 1,0 if smooth else 2,
                                  width-1 if smooth else width-2,height-1 if smooth else height-2,width-1,height-1,
                                  9,0,0,5 if smooth else 4,5,6,7,8,9,10,6,12]))
                m.mem[0x60D] = klist
                original = bytes(m.mem[0x5E2:0x5F6])
                root = bytes(m.mem[:8192])
                banks = {0:root,0x38:text,0x20:bytes(8192)}
                selected = [0,0]
                switched_sp = [None]
                def output(port,value):
                    if port & 255 == 0xB4:
                        selected[0] = value
                    elif port & 255 == 0xB5:
                        self.assertEqual(selected[0], 0)
                        if selected[1] == 0:
                            switched_sp[0] = m.cpu.sp
                        # A common-RAM SP is safe here only while the code
                        # does not touch it until MM0 has been restored.
                        self.assertEqual(m.cpu.sp, switched_sp[0])
                        self.assertLess(m.cpu.sp, 0x2000)
                        self.assertFalse(m.cpu.iff1)
                        banks[selected[1]] = bytes(m.mem[:8192])
                        selected[1] = value
                        m.mem[:8192] = banks[value]
                m.cpu.set_output_callback(output)
                m.run('screen_capture')
                self.assertFalse(m.cpu.af & 1)
                self.assertEqual(banks[0x20], text)
                self.assertEqual(selected[1], 0)
                self.assertEqual(m.mem[0x560], 0xC0)
                m.run('screen_init')
                self.assertEqual(m.mem[m.at('paint_limit')+1],20)
                self.assertEqual(m.mem[m.at('status_position')+2],24)
                banks[0x38] = bytes([0x5A])*8192
                m.put(0x5E2, bytes(20))
                m.run('screen_restore')
                self.assertEqual(banks[0x38], text)
                self.assertEqual(bytes(m.mem[0x5E2:0x5F6]), original)
                self.assertEqual(m.mem[0x60D], klist)
                self.assertEqual(m.mem[0x560], 0x40)
                self.assertEqual(selected[1], 0)
                m.run('screen_restore')  # repeated cleanup must be harmless
                self.assertEqual(m.mem[0x560], 0x40)

    def test_bottom_two_rows_are_reserved_in_normal_and_smooth_modes(self):
        for smooth,bottom,height in [(False,24,25),(True,23,24),(True,23,25)]:
            with self.subTest(smooth=smooth):
                m,io=self.setup_transfer()
                for n in range(30):io.disks['FD1'].add(f'F{n:02}',b'x',3)
                if smooth:
                    m.mem[0x5E9]=height-1
                    m.mem[0x5E7]=height-1
                    m.put('screen_smooth',b'\x01')
                    m.mem[0x5ED]=3
                m.run('screen_init')
                self.assertEqual(m.mem[0x5ED]&1,0)
                bottom,height=24,25
                m.mem[0x5ED]=3
                m.run('refresh_both')
                m.run('update_screen')
                listing={y:io.screen[y] for y in range(3,bottom-1)}
                self.assertEqual(len(listing),20)
                m.run('command_help',stop='event_loop')
                self.assertEqual({y:io.screen[y] for y in listing},listing)
                self.assertIn('C:コピー'.encode('cp932'),io.screen[bottom-1])
                self.assertIn('左右:切替'.encode('cp932'),io.screen[bottom])
                windows=[]
                def edit(svc):
                    if svc==0x6D:windows.append((m.cpu.h,m.cpu.d))
                    if svc==0x0C:
                        self.assertEqual(bytes(m.mem[0x5E4:0x5E8]),bytes([0,bottom-1,79,bottom]))
                        m.put(0xA01,b'FD2:/\r');m.cpu.de=0xA01;io.flags();return
                    io(svc)
                m.io=edit
                m.run('input_line',de=m.at('msg_path'))
                self.assertEqual(windows,[(bottom-1,2),(0,height)])
                self.assertEqual(m.mem[0x5ED],3)
                self.assertEqual(m.mem[m.at('input_active')],0)
                self.assertEqual({y:io.screen[y] for y in listing},listing)
                self.assertEqual(bytes(m.mem[0x5E4:0x5E8]),bytes([0,0,79,height-1]))
                m.run('show_status',de=m.at('msg_copy_directory'))
                self.assertEqual({y:io.screen[y] for y in listing},listing)

    def test_filer_forces_software_scroll_after_text_mode_setup(self):
        m=Machine()
        io=IOCS(m)
        def mode_switch(svc):
            if svc==0x66 and m.cpu.c==0 and m.cpu.a:
                m.mem[0x5ED] |= 1
            io(svc)
        m.io=mode_switch
        self.assertEqual(m.mem[m.at('screen_smooth')],0)
        m.run('screen_init')
        self.assertEqual(m.mem[0x5ED]&1,0)
        self.assertEqual(m.mem[m.at('status_position')+2],24)
        self.assertEqual(m.mem[m.at('paint_limit')+1],20)

    def test_input_iocs_error_restores_full_window_and_scroll_mode(self):
        m=Machine()
        io=IOCS(m)
        m.mem[0x5ED]=3
        m.run('io_install')
        m.put('io_sp',(0x1FE0).to_bytes(2,'little'))
        m.put('io_resume',(0x200).to_bytes(2,'little'))
        def fail(svc):
            if svc==0x0C:raise NonLocalIOCS(0x9C)
            io(svc)
        m.io=fail
        m.run('input_line',de=m.at('msg_path'))
        self.assertEqual(m.mem[m.at('io_code')],0x9C)
        self.assertEqual(m.mem[m.at('input_active')],0)
        self.assertEqual(m.mem[0x5ED],3)
        self.assertEqual(bytes(m.mem[0x5E4:0x5E8]),bytes([0,0,79,24]))

    def test_restore_crtc_scroll_origin_without_extra_linefeeds(self):
        for origin, fraction in [(0,0),(32,0),(0x370,3),(0x7D0,7)]:
            with self.subTest(origin=origin, fraction=fraction):
                m = Machine()
                io = IOCS(m)
                m.put(0x5EF, origin.to_bytes(2,'little'))
                m.mem[0x5F3] = fraction
                crtc = {1: origin&255, 2:origin>>8, 9:fraction}
                selected = [0]
                events = []
                def output(port,value):
                    if port & 255 == 0xF4:
                        selected[0] = value
                    elif port & 255 == 0xF5:
                        crtc[selected[0]] = value
                        events.append((selected[0],value))
                m.cpu.set_output_callback(output)
                text = bytes((i*17+i//80)&255 for i in range(2048))
                def visible():
                    address = crtc[1] | ((crtc[2]&7)<<8)
                    return bytes(text[(address+i)&0x7FF] for i in range(2000)), crtc[9]
                before = visible()
                m.run('screen_capture')
                m.run('screen_init')
                crtc.update({1:0,2:0,9:0})
                m.mem[0x5EF:0x5F1] = bytes(2)
                m.mem[0x5F3] = 0
                m.run('screen_restore')
                self.assertEqual(visible(),before)
                self.assertEqual(events[-3:],[(1,origin&255),(2,origin>>8),(9,fraction)])
                self.assertEqual(int.from_bytes(m.mem[0x5EF:0x5F1],'little'),origin)
                self.assertEqual(m.mem[0x5F3],fraction)
                self.assertNotIn(0x71,io.calls)
                count=len(events)
                m.run('screen_restore')
                self.assertEqual(len(events),count)

    def test_restore_original_cursor_blink_mode_through_iocs(self):
        # CURSW lives at 05D3h, outside the saved screen-work range.
        # Test all public TMOD modes, including BASIC's input-only mode.
        for mode in (0, 1, 2):
            with self.subTest(mode=mode):
                m = Machine()
                io = IOCS(m)
                m.mem[0x5D3] = mode
                changes = []
                def observe(svc):
                    if svc == 0x66 and m.cpu.c == 2:
                        changes.append((m.cpu.a, tuple(io.cursor)))
                    io(svc)
                m.io = observe
                m.run('screen_capture')
                m.run('screen_init')
                self.assertEqual(m.mem[0x5D3], 0)
                m.run('screen_restore')
                self.assertEqual(m.mem[0x5D3], mode)
                self.assertEqual(changes[-1], (mode, (0,0)))
                self.assertEqual(m.mem[0x560], 0x40)
                before = list(changes)
                m.run('screen_restore')
                self.assertEqual(changes, before)

    def test_screen_capture_without_free_block_leaves_display_untouched(self):
        m = Machine()
        io = IOCS(m)
        m.mem[0x540:0x570] = bytes([0xC0])*48
        before = bytes(m.mem[0x540:0x570])
        m.run('screen_capture')
        self.assertTrue(m.cpu.af & 1)
        self.assertEqual(m.mem[m.at('screen_saved')], 0)
        self.assertEqual(bytes(m.mem[0x540:0x570]), before)
        self.assertNotIn(0x70, io.calls)
        self.assertNotIn(0x6C, io.calls)

    def test_reference_layout_colors_details_and_mark_header(self):
        m, io = self.setup_transfer()
        io.disks['FD1'].add('OBJECT', b'abc', 1, load=0x4567, execute=0x89AB, protected=True)
        io.disks['FD1'].mkdir('FOLDER')
        m.run('refresh_both')
        m.run('update_screen')
        self.assertEqual(io.colors[(0,1)], 4)
        self.assertEqual(io.colors[(0,2)], 4)
        self.assertEqual(io.colors[(39,1)], 4)
        self.assertEqual(io.colors[(0,3)], 5)  # sorted FOLDER
        self.assertEqual(io.colors[(0,4)], 7)
        self.assertIn('選択'.encode('cp932'), io.screen[2])
        m.run('key_down', stop='event_loop')
        m.run('update_screen')
        self.assertIn('読込:4567'.encode('cp932'), io.screen[0])
        self.assertIn('実行:89AB'.encode('cp932'), io.screen[0])
        self.assertIn('保護'.encode('cp932'), io.screen[0])
        m.run('key_mark', stop='event_loop')
        m.run('update_screen')
        self.assertEqual(io.colors[(0,4)], 6)
        self.assertEqual(io.screen[2][7:12], b' 1/ 2')

    def banked_work_and_copy_windows(self, m):
        mapping = [0,8,9,10,11,18,17,15]
        originals = {i: bytes((j*13+i)&255 for j in range(8192)) for i in (4,5)}
        banks = {mapping[i]: originals[i] for i in (4,5)}
        banks.update({i: bytes([0xCC])*8192 for i in (0x20,0x21,0x22,0x23)})
        for i in (4,5):
            m.put(i*8192, originals[i])
        selected = [0]
        def switch(index, value):
            if index in (4,5):
                base = index*8192
                banks[mapping[index]] = bytes(m.mem[base:base+8192])
                m.mem[base:base+8192] = banks[value]
            mapping[index] = value
        def output(port, value):
            if port & 255 == 0xB4:
                selected[0] = value & 7
            elif port & 255 == 0xB5:
                switch(selected[0],value)
                selected[0] = (selected[0]+1)&7
        def inp(port):
            if port & 255 == 0xB5:
                result = mapping[selected[0]]
                selected[0] = (selected[0]+1)&7
                return result
            return 0
        m.cpu.set_output_callback(output)
        m.cpu.set_input_callback(inp)
        original_maps = bytes([0,8,9,10,11,12,12,12])
        m.put(0x570, original_maps)
        m.put(0x578, bytes([0,8,9,10,13,14,15,16]))
        m.put(0x580, bytes(mapping))
        return mapping, originals, original_maps, switch

    def test_dynamic_work_real_windows_copy_and_complete_restore(self):
        m, io = self.setup_transfer()
        mapping, originals, basic_map, switch = self.banked_work_and_copy_windows(m)
        saved_transfer = bytes(m.mem[0x578:0x580])
        content = bytes(range(256))*39
        folder = io.disks['FD1'].mkdir('DIR')
        io.disks['FD1'].add('FILE',content,3,folder)
        def real_return(svc):
            self.assertEqual(mapping[5], m.mem[m.at('work_buffer_block')])
            self.assertEqual(m.mem[0x57D],mapping[5])
            io(svc)
            switch(5,m.mem[0x585])  # ordinary IOCS restores CALL map
        m.io = real_return
        m.run('start',stop='event_loop')
        self.assertEqual(bytes(m.mem[0x560:0x563]), bytes([0xC0,0xC0,0x40]))
        m.cstr('panel_right','FD2:/')
        m.run('command_copy',stop='event_loop')
        self.assertEqual(io.payload('FD2:/DIR/FILE'),content)
        self.assertEqual(bytes(m.mem[0x560:0x563]), bytes([0xC0,0xC0,0x40]))
        self.assertEqual(mapping[4],11)
        m.run('quit')
        self.assertEqual(bytes(m.mem[0x560:0x563]), bytes([0x40]*3))
        self.assertEqual(mapping[5],18)
        for i in (4,5):
            self.assertEqual(bytes(m.mem[i*8192:(i+1)*8192]), originals[i])
        self.assertEqual(bytes(m.mem[0x570:0x578]),basic_map)
        self.assertEqual(bytes(m.mem[0x578:0x580]),saved_transfer)
        self.assertEqual(m.mem[0x585],18)
        m.run('emergency_cleanup')
        self.assertEqual(bytes(m.mem[0x560:0x563]),bytes([0x40]*3))
        m.run('start',stop='event_loop')
        m.run('quit')
        self.assertEqual(bytes(m.mem[0xA000:0xC000]), originals[5])
        self.assertEqual(bytes(m.mem[0x560:0x563]),bytes([0x40]*3))

    def test_dynamic_work_start_failure_unwinds_each_allocation(self):
        for free in (0,1):
            with self.subTest(free=free):
                m = Machine()
                io = IOCS(m)
                mapping, originals, basic_map, _ = self.banked_work_and_copy_windows(m)
                m.mem[0x540:0x570] = bytes([0xC0])*48
                m.mem[0x560:0x560+free] = bytes([0x40])*free
                table = bytes(m.mem[0x540:0x570])
                transfer = bytes(m.mem[0x578:0x580])
                # Pending CLOSE must survive a failed start without touching
                # unowned scratch memory or attempting disk I/O.
                m.put('source_open',b'\x01')
                m.cstr('src_path','FD1:/OLD/')
                m.run('start')
                self.assertEqual(bytes(m.mem[0x540:0x570]),table)
                self.assertEqual(bytes(m.mem[0x570:0x578]),basic_map)
                self.assertEqual(bytes(m.mem[0x578:0x580]),transfer)
                self.assertEqual(m.mem[0x585],18)
                self.assertEqual(m.mem[m.at('source_open')],1 if free == 0 else 0)
                self.assertEqual(m.string('src_path'),b'FD1:/OLD/')
                self.assertEqual(m.mem[m.at('running')],0)
                self.assertNotIn(0x70,io.calls)
                for i in (4,5):
                    self.assertEqual(bytes(m.mem[i*8192:(i+1)*8192]),originals[i])

    def test_dynamic_work_nonlocal_error_recovers_bank_before_cleanup(self):
        m, io = self.setup_transfer()
        mapping, originals, _, switch = self.banked_work_and_copy_windows(m)
        io.disks['FD1'].add('FILE',b'payload'*2000,3)
        m.run('start',stop='event_loop')
        m.cstr('panel_right','FD2:/')
        # Establish the event loop's nonlocal error boundary before C.
        m.put('io_sp',(0x1FE0).to_bytes(2,'little'))
        m.put('io_resume',m.at('io_operation_error').to_bytes(2,'little'))
        failed = [False]
        def fail(svc):
            if svc == 0x37 and not failed[0]:
                failed[0] = True
                # Even a dispatcher temporarily mapping the original banks
                # must be repaired before CLOSE uses dynamic scratch RAM.
                switch(4,11)
                switch(5,18)
                raise NonLocalIOCS(0xA4)
            if failed[0]:
                self.assertEqual(mapping[5],0x20)
            io(svc)
        m.io = fail
        m.run('command_copy',stop='event_loop')
        self.assertTrue(failed[0])
        self.assertEqual(bytes(m.mem[0x560:0x563]),bytes([0xC0,0xC0,0x40]))
        self.assertFalse(io.units)
        self.assertEqual(bytes(m.mem[0x8000:0xA000]), originals[4])
        m.io = io
        m.run('quit')
        self.assertEqual(bytes(m.mem[0xA000:0xC000]), originals[5])
        self.assertEqual(bytes(m.mem[0x560:0x563]),bytes([0x40]*3))

    def banked_copy_window(self, m):
        original = bytes((i*13+7)&255 for i in range(8192))
        m.mem[0x8000:0xA000] = original
        m.mem[0x57C] = 0x0D  # transfer map need not equal current MM4
        banks = {0x0B: original, 0x20: bytes(8192), 0x21: bytes(8192)}
        mapping = [0,8,9,10,0x0B,18,17,15]
        selected = [0]
        def switch(index, value):
            if index == 4:
                banks[mapping[4]] = bytes(m.mem[0x8000:0xA000])
                m.mem[0x8000:0xA000] = banks[value]
            mapping[index] = value
        def out(port, value):
            if port & 255 == 0xB4:
                selected[0] = value & 7
            elif port & 255 == 0xB5:
                switch(selected[0], value)
                selected[0] = (selected[0]+1)&7
        def inp(port):
            if port & 255 == 0xB5:
                v = mapping[selected[0]]
                selected[0] = (selected[0]+1)&7
                return v
            return 0
        m.cpu.set_output_callback(out)
        m.cpu.set_input_callback(inp)
        return original, mapping, banks, switch

    def test_8kb_physical_buffer_and_transfer_boundaries(self):
        for mode, size in [(1,8193),(2,16385),(3,8193),(4,8160),(4,16416)]:
            with self.subTest(mode=mode,size=size):
                m, io = self.setup_transfer()
                original, mapping, banks, _ = self.banked_copy_window(m)
                content = bytes((i*11+3)&255 for i in range(size))
                source = io.disks['FD1'].add('FILE', content, mode)
                m.put('item', source)
                m.cstr('src_path','FD1:/')
                m.cstr('dst_path','FD2:/')
                transfers = []
                def track(svc):
                    if svc in (0x42,0x40):
                        transfers.append((svc,m.cpu.a,m.cpu.de,m.cpu.bc))
                        self.assertEqual(mapping[4], 0x20)
                        self.assertEqual(m.mem[0x57C], 0x20)
                    io(svc)
                m.io = track
                m.run('copy_item')
                self.assertEqual(io.payload('FD2:/FILE'), content)
                self.assertEqual(mapping[4], 0x0B)
                self.assertEqual(bytes(m.mem[0x8000:0xA000]), original)
                self.assertEqual(m.mem[0x57C], 0x0D)
                self.assertEqual(m.mem[0x560], 0xC0)
                self.assertEqual(m.mem[m.at('copy_buffer_mapped')], 0)
                if mode in (1,2):
                    self.assertEqual([t[2] for t in transfers if t[1]==1], [8192]*(size//8192)+[size%8192])
                if mode == 4 and size>8192:
                    self.assertTrue(any(t[1]==5 and t[2]==8192 for t in transfers))
                m.run('copy_buffer_release')
                self.assertEqual(m.mem[0x560], 0x40)
                self.assertEqual(m.mem[m.at('copy_buffer_owned')], 0)
                m.run('copy_buffer_release')
                self.assertEqual(m.mem[0x561], 0x40)

    def test_8kb_buffer_is_released_after_batch_and_program_exit(self):
        m, io = self.setup_transfer()
        io.disks['FD1'].add('FILE', b'x'*9000, 3)
        m.run('start', stop='event_loop')
        self.assertEqual(m.mem[0x560], 0xC0)  # work
        self.assertEqual(m.mem[0x561], 0xC0)  # screen
        m.cstr('panel_right','FD2:/')
        m.run('refresh_both')
        m.run('command_copy', stop='event_loop')
        self.assertEqual(m.mem[0x562], 0x40)  # copy batch released
        self.assertEqual(m.mem[0x560], 0xC0)
        # Reserve again, as a direct/nested call might leave it owned.
        m.run('copy_buffer_enter')
        self.assertEqual(m.mem[0x562], 0xC0)
        m.run('quit')
        self.assertEqual(bytes(m.mem[0x560:0x562]), bytes([0x40,0x40]))
        self.assertEqual(m.mem[m.at('copy_buffer_owned')], 0)
        self.assertEqual(m.mem[m.at('copy_buffer_mapped')], 0)
        m.run('emergency_cleanup')
        self.assertEqual(bytes(m.mem[0x560:0x562]), bytes([0x40,0x40]))

    def test_8kb_buffer_error_restores_window_before_cleanup_and_releases(self):
        m, io = self.setup_transfer()
        original, mapping, banks, switch = self.banked_copy_window(m)
        io.disks['FD1'].add('FILE', b'original'*2000, 3)
        m.run('refresh_both')
        m.run('io_install')
        m.put('io_sp',(0x1FE0).to_bytes(2,'little'))
        m.put('io_resume',m.at('io_operation_error').to_bytes(2,'little'))
        m.put('screen_owned',b'\x01')
        failed = [False]
        def fail(svc):
            if svc == 0x37 and not failed[0]:
                failed[0] = True
                # Actual ERRX can restore BASIC's mapping before 059Eh.
                switch(4,0x0B)
                raise NonLocalIOCS(0xA4)
            if failed[0] and svc == 0x38:
                self.assertEqual(mapping[4],0x0B)
                self.assertEqual(m.mem[0x57C],0x0D)
            io(svc)
        m.io = fail
        m.run('command_copy',stop='event_loop')
        self.assertTrue(failed[0])
        self.assertEqual(mapping[4],0x0B)
        self.assertEqual(bytes(m.mem[0x8000:0xA000]),original)
        self.assertEqual(m.mem[0x57C],0x0D)
        self.assertEqual(m.mem[0x560],0x40)
        self.assertEqual(m.mem[m.at('copy_buffer_owned')],0)
        self.assertFalse(io.units)

    def test_8kb_buffer_cancel_and_no_free_block_do_not_leak(self):
        for cancel in (False,True):
            with self.subTest(cancel=cancel):
                m, io = self.setup_transfer()
                io.disks['FD1'].add('FILE',b'a'*9000,1)
                m.run('refresh_both')
                if not cancel:
                    m.mem[0x540:0x570] = bytes([0xC0])*48
                before = bytes(m.mem[0x540:0x570])
                def keyboard(svc):
                    if svc == 0x0D and m.cpu.a == 0 and m.mem[m.at('copy_buffer_mapped')]:
                        m.cpu.b = 0x1B
                        io.flags()
                        return
                    io(svc)
                m.io = keyboard
                m.run('command_copy',stop='event_loop')
                self.assertEqual(bytes(m.mem[0x540:0x570]),before)
                self.assertEqual(m.mem[m.at('copy_buffer_owned')],0)
                self.assertEqual(m.mem[m.at('copy_buffer_mapped')],0)
                self.assertEqual(io.payload('FD1:/FILE'),b'a'*9000)
                if not cancel:
                    self.assertFalse(any(0<e[0]<16 for _,e in io.entries('FD2',16)))

    def test_shared_stack_preserves_basic_frame_and_registers_on_exit(self):
        for free in (0, 1, 3):
            with self.subTest(free=free):
                m = Machine()
                io = IOCS(m)
                m.mem[0x560:0x563] = bytes([0x40])*free+bytes(3-free)
                io.answers.append(ord('Q'))
                original = dict(af=0x1234, bc=0x5678, de=0x9ABC,
                                hl=0xDEF0, ix=0x2468, iy=0x1357)
                # The caller's live stack lies above the CALL return address.
                caller = bytes(range(24))
                m.put(0x1FE2, caller)
                m.run('start', **original)
                self.assertEqual(m.cpu.sp, 0x1FE2)
                self.assertEqual(bytes(m.mem[0x1FE2:0x1FFA]), caller)
                for reg, value in original.items():
                    self.assertEqual(getattr(m.cpu, reg), value, reg)
                self.assertEqual(m.mem[m.at('running')], 0)

    def test_upper_12kb_image_and_shared_stack_reentry(self):
        m = Machine()
        data = (ARTIFACTS / 'MZFILER.bin').read_bytes()
        origin, work = m.at('load_entry'), m.at('work_area')
        self.assertEqual(origin, 0xD000)
        self.assertEqual(len(data), m.at('code_end')-origin)
        self.assertEqual(bytes(m.mem[origin+3:m.at('code_end')]), data[3:])
        self.assertEqual(bytes(m.mem[work:m.at('data_end')]), bytes(m.at('data_end')-work))
        self.assertEqual(int.from_bytes(m.mem[origin+1:origin+3], 'little'), m.at('start'))
        m.mem[0x4000:origin] = bytes([0x5A])*(origin-0x4000)
        m.mem[work] = 0xA5
        m.run('load_entry', stop='start')
        self.assertEqual(m.mem[work], 0xA5)
        self.assertEqual(bytes(m.mem[0x4000:origin]), bytes([0x5A])*(origin-0x4000))
        io = IOCS(m)
        m.run('start', stop='event_loop')
        self.assertEqual(m.cpu.sp, 0x1FE0-12)
        self.assertEqual(int.from_bytes(m.mem[m.at('basic_sp'):m.at('basic_sp')+2], 'little'), m.cpu.sp)
        m.run('screen_init')
        m.run('update_screen')
        self.assertEqual(bytes(m.mem[0x4000:0xA000]), bytes([0x5A])*(0xA000-0x4000))
        self.assertEqual(bytes(m.mem[0xC000:origin]), bytes([0x5A])*(origin-0xC000))
        self.assertEqual(m.at('COPYBUF'), 8192)
        self.assertEqual(m.at('DATA'), 0x8000)
        self.assertNotEqual(m.at('input'), m.at('DATA'))
        self.assertEqual(m.at('panel_right')-m.at('panel_left'), 262)
        self.assertLessEqual(m.at('data_end'), 0x10000)
        self.assertLessEqual(m.at('work_buffer_end'), 0xC000)

    def test_input_clears_logical_line_tail_before_getl(self):
        m = Machine()
        io = IOCS(m)
        cursor, cleared, prompts = [0, 0], set(), []
        typed = 'FD2:/日本語/'
        def editor(svc):
            c = m.cpu
            if svc == 0x6F:
                cursor[:] = [c.l, c.h]
            elif svc == 0x03:
                self.assertEqual(c.a, 5)
                cleared.add(tuple(cursor))
            elif svc == 0x65:
                prompts.append((tuple(cursor), m.string(c.de)))
            elif svc == 0x0C:
                self.assertEqual(tuple(cursor), (0, 24))
                self.assertIn((0,23), cleared)
                self.assertIn((0,24), cleared)
                # A screen editor includes the old logical tail unless
                # CTRL-E has terminated it, even after printing spaces.
                result = typed.encode('cp932')
                if (0,24) not in cleared:
                    result += b' old screen text'
                m.put(0xA01, result+b'\r')
                c.de = 0xA01
                io.flags()
                return
            io(svc)
        m.io = editor
        m.run('input_line', de=m.at('msg_path'))
        self.assertFalse(m.cpu.af & 1)
        self.assertEqual(m.string('input'), typed.encode('cp932'))
        self.assertIn(((0,23), m.string('msg_path')), prompts)
        self.assertEqual(m.mem[m.at('screen_dirty')], 1)

    def test_deep_copy_keeps_shared_common_stack_and_8kb_buffer_separate(self):
        m = Machine()
        io = IOCS(m)
        directory = 16
        for i in range(9):
            directory = io.disks['FD1'].mkdir(f'D{i}', directory)
        content = bytes(range(256))*6+b'last'
        io.disks['FD1'].add('FILE', content, 3, directory)
        m.put('item', io.lookup('FD1:/D0')[3][1])
        m.cstr('src_path', 'FD1:/')
        m.cstr('dst_path', 'FD2:/')
        m.put('operation', b'\x01')
        guard = 0x1800
        m.put(guard, bytes([0xA7])*128)
        minimum = [0x1FE0]
        def track(svc):
            minimum[0] = min(minimum[0], m.cpu.sp)
            io(svc)
        m.io = track
        m.run('copy_item', sp=0x1FE0)
        self.assertEqual(io.payload('FD2:/'+'/'.join(f'D{i}' for i in range(9))+'/FILE'), content)
        self.assertEqual(bytes(m.mem[guard:guard+128]), bytes([0xA7])*128)
        self.assertGreaterEqual(minimum[0], guard+512)

    def test_cursor_mark_and_scroll_use_incremental_drawing(self):
        m = Machine()
        io = IOCS(m)
        for i in range(24):
            io.disks['FD1'].add(f'FILE{i:02}', b'left', 3)
        io.disks['FD2'].add('RIGHT', b'right', 3)
        m.cstr('panel_left', 'FD1:/')
        m.cstr('panel_right', 'FD2:/')
        m.run('refresh_both')
        events, attrs, cursor = [], [[0]*80 for _ in range(25)], [0, 0]
        def display(svc):
            c = m.cpu
            if svc == 0x70 and not c.a & 3:
                events.append(('clear',))
                for row in attrs:
                    row[:] = [0]*80
            elif svc == 0x6F:
                cursor[:] = [c.l, c.h]
            elif svc == 0x65:
                events.append(('text', *cursor, m.string(c.de)))
            elif svc == 0x6B:
                x, y, w, h = c.l, c.h, c.e, c.d
                self.assertLessEqual(x+w, 80)
                self.assertLessEqual(y+h, 25)
                if c.c == 2:
                    events.append(('attr', x, y, w, h, c.a))
                    for row in attrs[y:y+h]:
                        row[x:x+w] = [c.a]*w
            io(svc)
        m.io = display
        m.run('screen_init')
        m.run('update_screen')
        events.clear()
        before = len(io.calls)
        m.run('key_down', stop='event_loop')
        m.run('update_screen')
        self.assertFalse(any(e[0]=='clear' for e in events))
        self.assertFalse(any(e[0]=='text' and 3<=e[2]<=23 for e in events))
        self.assertEqual([e for e in events if e[0]=='attr'],
                         [('attr',0,3,39,1,0), ('attr',0,4,39,1,1)])
        self.assertFalse(set(io.calls[before:]) & {0x39,0x7C,0x2C,0x7B})
        events.clear()
        m.run('update_screen')
        self.assertFalse(events, 'No state change must produce no screen I/O')
        m.run('key_mark', stop='event_loop')
        m.run('update_screen')
        rows = [e for e in events if e[0]=='text' and 3<=e[2]<=23]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1:3], (0,4))
        self.assertTrue(rows[0][3].startswith(b'*FILE01'))
        events.clear()
        m.run('key_right', stop='event_loop')
        m.run('update_screen')
        self.assertFalse(any(e[0]=='text' and 3<=e[2]<=23 for e in events))
        self.assertEqual(sum(bool(v) for row in attrs for v in row), 78)
        self.assertEqual(attrs[1][:39], [0]*39)
        self.assertEqual(attrs[1][40:79], [1]*39)
        self.assertEqual(attrs[3][40:79], [1]*39)
        m.run('key_left', stop='event_loop')
        m.run('update_screen')
        events.clear()
        m.run('key_page_down', stop='event_loop')
        m.run('update_screen')
        self.assertFalse(any(e[0]=='clear' for e in events))
        rows = [e for e in events if e[0]=='text' and 3<=e[2]<=23]
        self.assertEqual(len(rows),20, 'One text write per visible row')
        self.assertEqual([e[2] for e in rows],list(range(3,23)))
        self.assertTrue(all(e[3].strip() for e in rows), 'No leading blank pass on a full page')
        self.assertTrue(all(e[1]==0 for e in rows), 'Scroll must not redraw the other pane')
        self.assertEqual(sum(bool(v) for row in attrs for v in row), 78)
        self.assertEqual(attrs[1][:39], [1]*39)
        self.assertEqual(attrs[1][40:79], [0]*39)

    def test_scroll_writes_empty_tail_once_and_clears_stale_highlights(self):
        m,io=self.setup_transfer()
        for n in range(24):io.disks['FD1'].add(f'FILE{n:02}',b'left',3)
        io.disks['FD2'].add('RIGHT',b'right',3)
        m.run('screen_init')
        m.run('refresh_both')
        m.run('update_screen')
        p=m.at('panel_left')
        m.mem[p+257]=23
        m.mem[p+258]=20
        writes=[]
        def track(svc):
            if svc==0x65:writes.append((*io.cursor,m.string(m.cpu.de)))
            io(svc)
        m.io=track
        m.run('update_screen')
        rows=[e for e in writes if 3<=e[1]<23]
        self.assertEqual(len(rows),20)
        self.assertTrue(all(x==0 for x,y,text in rows))
        self.assertEqual([y for x,y,text in rows],list(range(3,23)))
        self.assertTrue(all(text.strip() for x,y,text in rows[:4]))
        self.assertTrue(all(text==b' '*39 for x,y,text in rows[4:]))
        self.assertTrue(all(io.screen[y][:39]==b' '*39 for y in range(7,23)))

    def test_shift_q_leaves_active_pane_current_after_other_device_io(self):
        for active in (0,1):
            with self.subTest(active=active):
                m=Machine()
                io=IOCS(m)
                left=io.disks['FD1'].mkdir('LEFT')
                right=io.disks['FD2'].mkdir('RIGHT')
                m.run('start',stop='event_loop')
                m.cstr('panel_left','FD1:/LEFT/')
                m.cstr('panel_right','FD2:/RIGHT/')
                m.put('active',bytes([active]))
                m.run('select_path',hl=m.at('panel_left') if active else m.at('panel_right'))
                m.run('dispatch_key',b=ord('Q'),c=4)
                self.assertEqual((io.device,io.directory),('FD2',right) if active else ('FD1',left))
                self.assertEqual(m.mem[m.at('running')],0)
                self.assertEqual(bytes(m.mem[0x560:0x563]),bytes([0x40]*3))

    def test_shift_q_selects_active_path_after_failed_pending_close(self):
        m=Machine()
        io=IOCS(m)
        left=io.disks['FD1'].mkdir('LEFT')
        io.disks['FD2'].mkdir('CLOSE')
        m.run('start',stop='event_loop')
        m.cstr('panel_left','FD1:/LEFT/')
        m.cstr('dst_path','FD2:/CLOSE/')
        m.put('target_open',b'\x01')
        attempts=[]
        def fail_close(svc):
            if svc==0x2E:io.flags();return
            if svc==0x38:
                attempts.append(io.device)
                raise NonLocalIOCS(0xA4)
            io(svc)
        m.io=fail_close
        m.run('dispatch_key',b=ord('Q'),c=4)
        self.assertEqual(attempts,['FD2'])
        self.assertEqual((io.device,io.directory),('FD1',left))
        self.assertEqual(m.mem[m.at('target_open')],1)
        self.assertEqual(m.string('dst_path'),b'FD2:/CLOSE/')
        self.assertEqual(m.mem[m.at('running')],0)

    def test_shift_q_still_exits_if_active_device_becomes_unavailable(self):
        m=Machine()
        io=IOCS(m)
        m.run('start',stop='event_loop')
        def unavailable(svc):
            if svc==0x7C:raise NonLocalIOCS(0xA1)
            io(svc)
        m.io=unavailable
        m.run('dispatch_key',b=ord('Q'),c=4)
        self.assertEqual(m.mem[m.at('io_code')],0xA1)
        self.assertEqual(m.mem[m.at('running')],0)
        self.assertEqual(bytes(m.mem[0x560:0x563]),bytes([0x40]*3))

    def test_cleanup_respects_active_text_area(self):
        for owned in (0, 1):
            with self.subTest(screen_owned=owned):
                m = Machine()
                m.put('running', b'\x01')
                m.put('screen_owned', bytes([owned]))
                width, rows = (80, 25) if owned else (40, 24)
                def screen(svc):
                    nonlocal rows
                    c = m.cpu
                    if svc == 0x70:
                        self.assertEqual(c.a, 0)
                    elif svc == 0x66:
                        if c.c == 1 and c.a == 1:
                            rows = 24
                    elif svc == 0x6F:
                        self.assertLess(c.l, width)
                        self.assertLess(c.h, rows)
                    else:
                        self.fail(f'Unexpected cleanup SVC {svc:02x}')
                m.io = screen
                m.run('emergency_cleanup')
                self.assertEqual(m.mem[m.at('running')], 0)
                self.assertEqual(m.mem[m.at('screen_owned')], 0)

    def test_missing_drive_isolated_and_retry_restores_listing(self):
        m = Machine()
        io = IOCS(m)
        io.disks['FD2'].add('HEALTHY', b'ok', 3)
        m.put(0x59E, b'\x45\x25')
        m.put(0x580, bytes([0, 8, 21, 20, 19, 18, 17, 15]))
        ports = []
        m.cpu.set_output_callback(lambda port, value: ports.append((port & 255, value)))
        def missing(svc):
            if svc == 0x39 and io.device == 'FD1':
                raise NonLocalIOCS(0xA1)
            io(svc)
        m.io = missing
        io.current_path = 'FD2:/'
        m.run('start', stop='event_loop')
        m.cstr('panel_left', 'FD1:/')
        m.run('refresh_both')
        left, right = m.at('panel_left'), m.at('panel_right')
        self.assertEqual(m.mem[left+256], 0)
        self.assertEqual(m.mem[left+261], 0xA1)
        self.assertEqual(m.mem[right+256], 1)
        self.assertEqual(m.mem[right+261], 0)
        self.assertEqual(ports[-6:], [(0xB4, 1), (0xB5, 8), (0xB5, 21), (0xB5, 20), (0xB4, 5), (0xB5, 0x20)])
        io.disks['FD1'].add('INSERTED', b'now ready', 3)
        m.io = io
        m.run('refresh_both')
        self.assertEqual(m.mem[left+256], 1)
        self.assertEqual(m.mem[left+261], 0)
        m.run('quit')
        self.assertEqual(bytes(m.mem[0x59E:0x5A0]), b'\x45\x25')
        self.assertEqual(m.mem[m.at('running')], 0)

    def test_errx_restores_map_before_entering_high_ram_hook(self):
        m = Machine()
        io = IOCS(m)
        original = bytes([0, 8, 9, 10, 11, 12, 12, 12])
        caller = bytes([0, 8, 9, 10, 11, 18, 17, 15])
        m.put(0x570, original)
        m.put(0x580, caller)
        m.put(0x59E, b'\x45\x25')
        # Real ERRX dispatches 059Eh only AFTER restoring 0570h's map.
        # Model that ordering with executable common-RAM Z80 code.
        m.error_dispatch = 0xD00
        m.put(0xD00, bytes.fromhex('21700501b508f5afd3b4edb3f12a9e05e9'))
        mapping = list(caller)
        slot = 0
        restored = []
        def output(port, value):
            nonlocal slot
            if port & 255 == 0xB4:
                slot = value & 7
            elif port & 255 == 0xB5:
                mapping[slot] = value
                slot = (slot+1) & 7
                restored.append(value)
                if slot == 0:
                    expected = bytearray(caller)
                    expected[5] = m.mem[m.at('work_buffer_block')]
                    self.assertEqual(bytes(mapping), bytes(expected),
                                     'ERRX would hide the hook and stack in BASIC banks')
        m.cpu.set_output_callback(output)
        def unformatted(svc):
            if svc == 0x39 and io.device == 'FD1':
                raise NonLocalIOCS(0x9C)
            io(svc)
        m.io = unformatted
        m.run('start', stop='event_loop')
        expected = bytearray(caller)
        expected[5] = m.mem[m.at('work_buffer_block')]
        self.assertEqual(bytes(m.mem[0x570:0x578]), bytes(expected))
        self.assertEqual(m.mem[m.at('panel_left')+261], 0x9C)
        self.assertGreaterEqual(len(restored), 11)
        self.assertEqual(bytes(mapping), bytes(expected))
        m.run('quit')
        self.assertEqual(bytes(m.mem[0x570:0x578]), original)
        self.assertEqual(bytes(m.mem[0x59E:0x5A0]), b'\x45\x25')
        m.run('start', stop='event_loop')
        m.run('quit')
        self.assertEqual(bytes(m.mem[0x570:0x578]), original)

    def test_sector_read_failure_preserves_caller_buffer(self):
        m = Machine()
        io = IOCS(m)
        m.put(0x59E, b'\x45\x25')
        m.run('io_install')
        m.put('panel_left', b'FD1:/\0')
        m.put('io_resume', (0x200).to_bytes(2, 'little'))
        m.put('io_sp', (0x1FE0).to_bytes(2, 'little'))
        m.put('SECTOR', bytes([0xAA])*256)
        def failing_read(svc):
            if svc == 0x7C:
                m.cpu.a = 0xA1
                io.flags(carry=True)
                return
            io(svc)
        m.io = failing_read
        m.run('raw_read', hl=m.at('SECTOR'), bc=15, de=256)
        self.assertEqual(bytes(m.mem[m.at('SECTOR'):m.at('SECTOR')+256]), bytes([0xAA])*256)
        self.assertEqual(m.mem[m.at('io_code')], 0xA1)

    def test_write_failure_and_second_close_error_are_bounded(self):
        m = Machine()
        io = IOCS(m)
        m.run('io_install')
        m.put('io_resume', (0x200).to_bytes(2, 'little'))
        m.put('io_sp', (0x1FE0).to_bytes(2, 'little'))
        attempts = []
        def failing_write(svc):
            if svc == 0x7C:
                attempts.append(m.cpu.bc)
                m.cpu.a = 0xA4
                io.flags(carry=True)
                return
            io(svc)
        m.io = failing_write
        m.run('raw_write', hl=m.at('DATA'), bc=70, de=512)
        self.assertEqual(attempts, [70])
        self.assertEqual(m.mem[m.at('io_code')], 0xA4)
        m.put('source_open', b'\x01')
        m.put('target_open', b'\x01')
        m.cstr('src_path', 'FD1:/')
        m.cstr('dst_path', 'FD2:/')
        seen = []
        def failing_close(svc):
            if svc == 0x2E:
                io.flags()
            elif svc == 0x38:
                seen.append(m.cpu.a)
                raise NonLocalIOCS(0xA1)
            else:
                io(svc)
        m.io = failing_close
        m.run('io_close_pending')
        self.assertEqual(seen, [0x81, 0x80])
        self.assertEqual(m.mem[m.at('source_open')], 1)
        self.assertEqual(m.mem[m.at('target_open')], 1)
        self.assertEqual(m.mem[m.at('io_code')], 0xA4)
        # On a later attempt IOCS reports both units already closed.
        m.io = io
        m.run('io_close_pending')
        self.assertEqual(m.mem[m.at('source_open')], 0)
        self.assertEqual(m.mem[m.at('target_open')], 0)

    def setUp(self):
        self.m = Machine()

    def test_dates_against_bitstream(self):
        rng = random.Random(2500)
        values = [dt.datetime(2000, 2, 29, 23, 59), dt.datetime(2099, 12, 31, 23, 59)]
        for _ in range(150):
            values.append(dt.datetime(2000, 1, 1) + dt.timedelta(minutes=rng.randrange(36525 * 1440)))
        for value in values:
            with self.subTest(value=value):
                self.m.cstr("input", value.strftime("%y%m%d%H%M"))
                self.m.run("parse_date")
                self.assertFalse(self.m.cpu.af & 1)
                p = self.m.at("packed_date")
                self.assertEqual(bytes(self.m.mem[p:p + 4]), pack_date(value))
                self.m.run("format_date", hl=p)
                self.assertEqual(self.m.string("date_text"), value.strftime("%y/%m/%d %H:%M").encode())

    def test_invalid_dates(self):
        for text in ["", "2602290000", "2600000000", "2613310000", "2604310000",
                     "2611052400", "2611052360", "26110509000", "2611050x00"]:
            self.m.cstr("input", text)
            self.m.run("parse_date")
            self.assertTrue(self.m.cpu.af & 1, text)

    def test_decimal24(self):
        for n in [0, 9, 10, 65535, 65536, 70016, 524288, 2097120, 9999999]:
            self.m.run("decimal24", hl=n & 65535, d=n >> 16)
            self.assertEqual(self.m.string("number_buffer"), f"{n:7d}".encode())

    def test_sjis_name_validation(self):
        for name in ["A", "1234567890123456", "日本語ソ", "テスト"]:
            self.m.cstr("input", name)
            self.m.run("validate_name")
            self.assertFalse(self.m.cpu.af & 1, name)
        for name in ["", ".", "..", "12345678901234567", "A/B", "A:B", "*", "?"]:
            self.m.cstr("input", name)
            self.m.run("validate_name")
            self.assertTrue(self.m.cpu.af & 1, name)

    def test_path_canonicalization(self):
        for source, expected in [("1:", "FD1:/"), ("hd1:/A", "HD1:/A/"),
                                 ("EMM:/日本語ソ/", "EMM:/日本語ソ/")]:
            self.m.cstr("input", source)
            self.m.run("validate_path")
            self.assertFalse(self.m.cpu.af & 1, source)
            self.assertEqual(self.m.string("input"), expected.encode("cp932"))

    def test_copy_all_file_types(self):
        for mode, size in [(1, 12345), (2, 4131), (3, 1028), (3, 0), (4, 70016), (4, 32)]:
            with self.subTest(mode=mode, size=size):
                m = Machine()
                io = IOCS(m)
                payload = bytes(range(256)) * (size // 256) + bytes(range(size % 256))
                source = io.disks["FD1"].add("日本語ソ", payload, mode, load=0x9000,
                                             execute=0x9123, protected=True)
                m.put("item", source)
                m.cstr("src_path", "FD1:/")
                m.cstr("dst_path", "FD2:/")
                m.run("copy_item")
                self.assertEqual(io.payload("FD2:/日本語ソ"), payload)
                copied = io.lookup("FD2:/日本語ソ")[3][1]
                self.assertEqual(copied[:30], source[:30])
                self.assertFalse(io.units)

    def test_copy_preserves_opaque_entry_bytes_for_all_file_types(self):
        for mode in (1, 2, 3, 4):
            with self.subTest(mode=mode):
                m, io = self.setup_transfer()
                content = bytes(range(256))*5
                source = io.disks['FD1'].add('OPAQUE', content, mode, load=0x9234, execute=0x9567)
                source[8:18] = bytes(range(0xA0,0xAA))  # padding after name CR
                source[18:20] = bytes([0xAD,0xE7])
                source[26:30] = pack_date(dt.datetime(1993,7,16,12,34))
                pos = io.lookup('FD1:/OPAQUE')[3][0]
                io.disks['FD1'].raw[pos:pos+32] = source
                # Force a different destination allocation/reference record.
                io.disks['FD2'].add('PADDING', bytes(8192), 1)
                before = bytes(io.disks['FD1'].raw)
                m.put('item', source)
                m.cstr('src_path', 'FD1:/')
                m.cstr('dst_path', 'FD2:/')
                m.run('copy_item')
                copied = io.lookup('FD2:/OPAQUE')[3][1]
                self.assertEqual(copied[:30], source[:30])
                self.assertNotEqual(copied[30:32], source[30:32])
                self.assertEqual(io.payload('FD2:/OPAQUE'), content)
                self.assertEqual(bytes(io.disks['FD1'].raw), before)
                self.assertEqual(len(io.writes), 1, 'One final metadata write per file')

    def test_renamed_transfer_sets_whole_metadata_after_rename(self):
        m, io = self.setup_transfer()
        source = io.disks['FD1'].add('SOURCE', b'payload', 3)
        source[18:20] = bytes([0x7F,0xB6])
        source[26:30] = pack_date(dt.datetime(1987,3,4,5,6))
        p = io.lookup('FD1:/SOURCE')[3][0]
        io.disks['FD1'].raw[p:p+32] = source
        m.run('refresh_both')
        m.run('selected_entry')
        m.cstr('src_path','FD1:/')
        m.cstr('dst_path','FD2:/')
        m.cstr('copy_name','名前ソ')
        def rename_sets_time(svc):
            name = None
            if svc == 0x3E:
                name = bytes(m.mem[m.cpu.de:m.cpu.de+m.cpu.b]).decode('cp932')
            io(svc)
            if name:
                p = io.lookup('FD2:/'+name)[3][0]
                io.disks['FD2'].raw[p+26:p+30] = pack_date(dt.datetime(2001,1,1))
        m.io = rename_sets_time
        m.run('copy_item')
        copied = io.lookup('FD2:/名前ソ')[3][1]
        self.assertEqual(copied[0], source[0])
        self.assertEqual(copied[18:30], source[18:30])
        self.assertEqual(io.payload('FD2:/名前ソ'), b'payload')
        self.assertEqual(io.lookup('FD1:/SOURCE')[3][1], bytes(source))

    def test_directory_entry_copy_preserves_dot_names_and_destination_links(self):
        m, io = self.setup_transfer()
        sector = io.disks['FD1'].mkdir('DIR')
        io.disks['FD1'].add('CHILD', b'data', 3, sector)
        p, value = io.lookup('FD1:/DIR')[3]
        source = bytearray(value)
        source[18:20] = bytes([0xE9,0xA3])
        source[22:26] = bytes([0x12,0x34,0x56,0x78])
        io.disks['FD1'].raw[p:p+32] = source
        io.disks['FD2'].add('FILL', bytes(4096), 1)
        m.run('refresh_both')
        m.run('command_copy', stop='event_loop')
        self.assertEqual(io.input_defaults,['FD2:/'])
        parent = io.lookup('FD2:/DIR')[3][1]
        child_sector = int.from_bytes(parent[30:32], 'little')
        self.assertNotEqual(child_sector, sector)
        self.assertEqual(parent[18:30], source[18:30])
        dot = next(e for _,e in io.entries('FD2', child_sector) if io.name(e)=='.')
        up = next(e for _,e in io.entries('FD2', child_sector) if io.name(e)=='..')
        self.assertEqual(dot[18:30], source[18:30])
        self.assertEqual(int.from_bytes(dot[30:32],'little'), child_sector)
        self.assertEqual(int.from_bytes(up[30:32],'little'), 16)
        self.assertEqual(io.payload('FD2:/DIR/CHILD'), b'data')

    def test_move_final_entry_write_failure_keeps_source_and_backup(self):
        m, io = self.setup_transfer()
        original = io.disks['FD1'].add('SAME', b'new data', 3, protected=True)
        io.disks['FD2'].add('SAME', b'previous data', 3)
        m.run('refresh_both')
        m.run('io_install')
        m.put('io_sp', (0x1FE0).to_bytes(2,'little'))
        m.put('io_resume', m.at('io_operation_error').to_bytes(2,'little'))
        m.put('screen_owned', b'\x01')
        def fail_entry_write(svc):
            if svc == 0x7C and m.cpu.ix == 0x2222:
                raise NonLocalIOCS(0xA4)
            io(svc)
        m.io = fail_entry_write
        m.run('command_move', stop='event_loop')
        self.assertEqual(io.lookup('FD1:/SAME')[3][1], bytes(original))
        self.assertEqual(io.payload('FD1:/SAME'), b'new data')
        self.assertEqual(io.payload('FD2:/SAME'), b'new data')
        backup = [io.name(e) for _,e in io.entries('FD2',16) if 0<e[0]<16 and io.name(e).startswith('~B')]
        self.assertEqual(len(backup), 1)
        self.assertEqual(io.payload('FD2:/'+backup[0]), b'previous data')
        self.assertEqual(m.mem[m.at('io_code')], 0xA4)

    def test_attribute_edit_still_changes_only_wp_bit(self):
        m, io = self.setup_transfer()
        source = io.disks['FD1'].add('ITEM', b'xyz', 3)
        source[18:20] = bytes([0xD4,0xAC])
        p = io.lookup('FD1:/ITEM')[3][0]
        io.disks['FD1'].raw[p:p+32] = source
        modified = bytearray(source)
        modified[18] |= 1
        m.put('transfer_item', modified)
        m.put('meta_kind', b'\x01')
        m.cstr('src_path', 'FD1:/')
        m.cstr('item_name', 'ITEM')
        before = bytes(io.disks['FD1'].raw)
        m.run('patch_metadata', hl=m.at('src_path'), de=m.at('item_name'))
        after = bytes(io.disks['FD1'].raw)
        self.assertEqual(after[:p+18], before[:p+18])
        self.assertEqual(after[p+18], source[18]|1)
        self.assertEqual(after[p+19:], before[p+19:])

    def test_metadata_only_changes_requested_bits(self):
        io = IOCS(self.m)
        source = io.disks["FD1"].add("OBJECT", b"xyz", load=0x9000, execute=0x9123)
        self.m.put("transfer_item", source)
        self.m.cstr("src_path", "FD1:/")
        self.m.cstr("item_name", "OBJECT")
        self.m.put("meta_kind", b"\x02")
        date = pack_date(dt.datetime(2099, 12, 31, 23, 59))
        self.m.put("packed_date", date)
        before = bytes(io.disks["FD1"].raw)
        self.m.run("patch_metadata", hl=self.m.at("src_path"), de=self.m.at("item_name"))
        after = bytes(io.disks["FD1"].raw)
        p = io.lookup("FD1:/OBJECT")[3][0]
        self.assertEqual(after[:p + 26], before[:p + 26])
        self.assertEqual(after[p + 26:p + 30], date)
        self.assertEqual(after[p + 30:], before[p + 30:])

    def test_recursive_copy_and_delete(self):
        io = IOCS(self.m)
        d = io.disks["FD1"].mkdir("TREE")
        io.disks["FD1"].add("ONE", b"one", 3, d)
        io.disks["FD1"].add("TWO", b"two", 3, d)
        sub = io.disks["FD1"].mkdir("CHILD", d)
        io.disks["FD1"].add("THREE", b"three", 3, sub)
        io.disks["FD1"].add("RANDOM", bytes(range(256)) * 273 + bytes(128), 4, sub)
        self.m.put("item", io.lookup("FD1:/TREE")[3][1])
        self.m.cstr("src_path", "FD1:/")
        self.m.cstr("dst_path", "FD2:/")
        self.m.put("operation", b"\x01")
        self.m.run("copy_item")
        for file, payload in [("ONE", b"one"), ("TWO", b"two"), ("CHILD/THREE", b"three")]:
            self.assertEqual(io.payload("FD2:/TREE/" + file), payload)
        self.assertEqual(io.payload("FD2:/TREE/CHILD/RANDOM"), bytes(range(256)) * 273 + bytes(128))
        self.m.put("item", io.lookup("FD2:/TREE")[3][1])
        self.m.cstr("src_path", "FD2:/")
        self.m.put("operation", b"\x02")
        self.m.run("delete_item")
        self.assertIsNone(io.lookup("FD2:/TREE")[3])

    def test_overwrite_and_skip(self):
        io = IOCS(self.m)
        original = io.disks['FD1'].add('SAME', b'new\0data', 3)
        io.disks['FD2'].add('SAME', b'old data', 3, protected=True)
        self.m.cstr('src_path', 'FD1:/')
        self.m.cstr('dst_path', 'FD2:/')
        self.m.put('item', original)
        io.answers.extend(b'S')
        self.m.run('copy_item')
        self.assertEqual(io.payload('FD2:/SAME'), b'old data')
        io.answers.extend(b'YY')
        self.m.run('copy_item')
        self.assertEqual(io.payload('FD2:/SAME'), b'new\0data')
        self.assertEqual([io.name(e) for _, e in io.entries('FD2', 16) if 0 < e[0] < 16], ['SAME'])

    def test_skipped_child_keeps_parent_directory(self):
        io = IOCS(self.m)
        d = io.disks['FD1'].mkdir('TREE')
        io.disks['FD1'].add('KEEP', b'keep', 3, d, protected=True)
        io.disks['FD1'].add('REMOVE', b'remove', 3, d)
        self.m.put('item', io.lookup('FD1:/TREE')[3][1])
        self.m.cstr('src_path', 'FD1:/')
        self.m.cstr('dst_path', 'FD2:/')
        self.m.put('operation', b'\x02')
        io.answers.extend(b'YS')
        self.m.run('delete_item')
        self.assertEqual(io.payload('FD1:/TREE/KEEP'), b'keep')
        self.assertIsNone(io.lookup('FD1:/TREE/REMOVE')[3])

    def test_marked_batch_and_empty_panel(self):
        io = IOCS(self.m)
        for name in ['A', 'B', 'C']:
            io.disks['FD1'].add(name, name.encode(), 3)
        self.m.cstr('panel_left', 'FD1:/')
        self.m.cstr('panel_right', 'FD2:/')
        self.m.run('refresh_both')
        p = self.m.at('panel_left')
        self.m.mem[p + 192] = self.m.mem[p + 194] = 1
        self.m.put('ui_sp', (0x1FE0).to_bytes(2, 'little'))
        self.m.run('batch_command', a=1, stop='event_loop')
        self.assertEqual(io.payload('FD2:/A'), b'A')
        self.assertIsNone(io.lookup('FD2:/B')[3])
        self.assertEqual(io.payload('FD2:/C'), b'C')
        self.m.put('active', b'\x01')
        self.m.mem[self.m.at('panel_right') + 256] = 0
        self.m.run('selected_entry')
        self.assertTrue(self.m.cpu.af & 0x40)

    def test_copy_error_aborts_batch_and_closes_only_owned_units(self):
        m = Machine()
        io = IOCS(m)
        for name in ['A', 'B']:
            io.disks['FD1'].add(name, name.encode(), 3)
        m.cstr('panel_left', 'FD1:/')
        m.cstr('panel_right', 'FD2:/')
        m.run('refresh_both')
        p = m.at('panel_left')
        m.mem[p+192:p+194] = b'\x01\x01'
        m.run('io_install')
        m.put('ui_sp', (0x1FE0).to_bytes(2, 'little'))
        m.put('io_sp', (0x1FE0).to_bytes(2, 'little'))
        m.put('io_resume', m.at('io_operation_error').to_bytes(2, 'little'))
        m.put('screen_owned', b'\x01')
        writes = []
        def write_error(svc):
            if svc == 0x37:
                writes.append(m.mem[m.cpu.de])
                raise NonLocalIOCS(0xA4)
            io(svc)
        m.io = write_error
        m.run('batch_command', a=1, stop='event_loop')
        self.assertEqual(writes, [ord('A')])
        self.assertIsNone(io.lookup('FD2:/B')[3])
        self.assertFalse(io.units)
        self.assertEqual(m.mem[m.at('io_code')], 0xA4)
        self.assertIn('IOCSエラー A4'.encode('cp932'), bytes(m.mem[m.at('io_error_message'):m.at('io_error_message')+80]))

    def test_free_capacity_uses_bitmap_multiplier(self):
        io = IOCS(self.m)
        raw = io.disks['FD1'].raw
        for multiplier in (1, 2, 8, 32):
            struct.pack_into('<HH', raw, 15 * 256 + 2, 200, 1280)
            raw[15 * 256 + 255] = multiplier - 1
            self.m.run('disk_free_kb')
            self.assertEqual(self.m.cpu.de, (1280 - 200) * multiplier // 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
