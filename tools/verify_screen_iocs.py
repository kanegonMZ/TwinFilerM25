"""Run real screen IOCS from a private local BASIC-M25 RAM/ROM snapshot.
Only memory-bank I/O and blanking status are modelled. No disk is touched.
Usage: python -X utf8 tools/verify_screen_iocs.py --ram tmp/two-rows-error.ram
"""
from pathlib import Path
import argparse
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tmp/testdeps'))
import z80


def verify(ram_path, smooth):
    ram = ram_path.read_bytes()
    rom = (ROOT / '参考/Emulator/IPL.ROM').read_bytes()
    assert len(ram) == 0x40000 and len(rom) == 0x8000
    cpu = z80.Z80Machine()
    mem = cpu.memory
    banks = {i: ram[i*8192:(i+1)*8192] for i in range(32)}
    banks.update({i: bytes(8192) for i in range(32,64)})
    banks.update({0x34+i: rom[i*8192:(i+1)*8192] for i in range(4)})
    mapping = list(ram[0x580:0x588])
    selected = 0
    blank_reads = 0
    graphics_index = 0
    graphics_regs = bytearray(32)
    for i, bank in enumerate(mapping):
        mem[i*8192:(i+1)*8192] = banks[bank]

    def output(port, value):
        nonlocal selected, graphics_index
        if port & 255 == 0xB4:
            selected = value & 7
        elif port & 255 == 0xB5:
            base = selected*8192
            banks[mapping[selected]] = bytes(mem[base:base+8192])
            mapping[selected] = value
            mem[base:base+8192] = banks[value]
            selected = (selected+1)&7
        elif port & 255 == 0xBC:
            graphics_index = value
        elif port & 255 == 0xBD:
            graphics_regs[graphics_index & 31] = value
            if graphics_index & 0x80:
                graphics_index = (graphics_index & 0xFC) | ((graphics_index + 1) & 3)

    def input_port(port):
        nonlocal selected, blank_reads
        if port & 255 == 0xB5:
            value = mapping[selected]
            selected = (selected+1)&7
            return value
        if port & 255 in (0xF4,0xF5,0xF6,0xF7):
            blank_reads += 1
            return 3 if blank_reads % 64 < 32 else 0
        return 3

    cpu.set_output_callback(output)
    cpu.set_input_callback(input_port)
    labels = {n:int(v,16) for n,v in re.findall(
        r'^(\S+)\s+EQU\s+0([0-9A-F]+)H',
        (ROOT / 'build/MZFILER.lst').read_text(), re.M)}
    binary = (ROOT / 'build/MZFILER.bin').read_bytes()
    origin = labels['load_entry']
    mem[origin:origin+len(binary)] = binary
    mem[labels['work_area']:labels['data_end']] = bytes(labels['data_end']-labels['work_area'])
    mem[0x578:0x580] = mem[0x580:0x588]
    mem[0x570:0x578] = mem[0x580:0x588]
    mem[0x5ED] = 3 if smooth else 2
    last = 23 if smooth else 24
    mem[0x5E4:0x5EA] = bytes([0,0,79,last,79,last])
    mem[0x5E2:0x5E4] = bytes([3,4])
    saved = bytes(mem[0x5E2:0x5F6])
    table = bytes(mem[0x540:0x570])
    klist, cursor = mem[0x60D], mem[0x5D3]
    cpu.set_breakpoint(0x200)
    cpu.set_breakpoint(0xAC)

    def invoke(name, *, stop=0x200):
        cpu.sp = 0x1FE0
        mem[cpu.sp:cpu.sp+2] = struct.pack('<H',0x200)
        cpu.pc = labels[name]
        for _ in range(500):
            cpu.ticks_to_stop = 100_000
            cpu.run()
            if cpu.pc == stop:
                return
            if cpu.pc == 0xAC:
                raise AssertionError(f'{name}: IOCS {cpu.a:02X}')
        raise AssertionError(f'{name}: timeout at {cpu.pc:04X}')

    invoke('screen_capture')
    assert not cpu.af & 1, 'No snapshot block'
    invoke('screen_init')
    assert mem[0x5ED] & 1 == 0
    assert bytes(mem[0x5E4:0x5EA]) == bytes([0,0,79,24,79,24])
    assert mem[labels['status_position']+2] == 24
    assert mem[labels['paint_limit']+1] == 20
    # Run the real print and partial-clear services around a refused
    # DELETE. Replace only the blocking keyboard call.
    vram = bytearray(8192)
    banks[0x38] = vram
    key_read = labels['read_operation_key']
    event = labels['event_loop']
    cpu.set_breakpoint(key_read)
    cpu.set_breakpoint(event)
    invoke('command_delete',stop=key_read)
    with_message = banks[0x38]
    assert with_message != vram
    cpu.clear_breakpoint(key_read)
    cpu.bc = 0x9580  # ESC special key
    cpu.pc = int.from_bytes(mem[cpu.sp:cpu.sp+2],'little')
    cpu.sp += 2
    for _ in range(500):
        cpu.ticks_to_stop = 100_000
        cpu.run()
        if cpu.pc == event:
            break
        if cpu.pc == 0xAC:
            raise AssertionError(f'DELETE cancel: IOCS {cpu.a:02X}')
    else:
        raise AssertionError(f'DELETE cancel: timeout at {cpu.pc:04X}')
    # Compare the character plane. TCLR also resets cell attributes.
    cleared = banks[0x38]
    assert cleared[:23*80] == with_message[:23*80]
    assert len(set(cleared[23*80:25*80])) == 1
    assert cleared[23*80:25*80] != with_message[23*80:25*80]
    cpu.clear_breakpoint(event)
    viewport = struct.pack('<4H', 16, 12, 287, 175)
    mem[0xD61:0xD69] = viewport
    invoke('graphics_restore')
    visible = bytes(graphics_regs[8:14])
    assert visible[4:] == bytes((4, 72))
    mem[labels['graphics_hidden']] = 1
    cpu.a = 1
    invoke('graphics_output')
    assert graphics_regs[12:14] == b'\0\0'
    assert bytes(mem[0xD61:0xD69]) == viewport
    cpu.a = 0
    invoke('graphics_output')
    assert bytes(graphics_regs[8:14]) == visible
    cpu.a = 1
    invoke('graphics_output')
    invoke('screen_restore')
    assert bytes(graphics_regs[8:14]) == visible
    assert bytes(mem[0x5E2:0x5F6]) == saved
    assert mem[0x60D] == klist and mem[0x5D3] == cursor
    assert bytes(mem[0x540:0x570]) == table
    print(f'OK original smooth={smooth}: software scroll / 25 rows / 20 entries; graphics viewport restored')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ram', type=Path, required=True)
    args = parser.parse_args()
    verify(args.ram, False)
    verify(args.ram, True)
