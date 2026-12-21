"""Read-only IOCS deletion/exit integration probe using a private local RAM snapshot and ROM.

The actual BASIC-M25 parser, DIR, DELET, MKDIR, CHDIR and PWD run on Z80. Only screen/key calls
and the device sector-driver boundary are replaced. No mounted disk is touched.
Run with Python 3.12 plus tests/requirements.txt:
        python -X utf8 tools/verify_delete_iocs.py --ram tmp/scroll-ram.bin
The 256KiB RAM dump must contain a booted BASIC-M25 V2.0B with EMM registered.
ROM and RAM snapshots are never embedded or redistributed by this script.
"""
from pathlib import Path
import sys,struct
sys.path.insert(0,'tmp/testdeps');sys.path.insert(0,'tools')
import z80
from build import Disk

def verify(ram_path, rom_path, device, variant, before=False):
    c=z80.Z80Machine();m=c.memory
    ram=bytearray(Path(ram_path).read_bytes());rom=Path(rom_path).read_bytes()
    assert len(ram)==0x40000 and len(rom)==0x8000
    banks={i:bytes(ram[i*8192:(i+1)*8192]) for i in range(32)}
    banks.update({i:bytes(8192) for i in range(32,64)})
    for i in range(4):banks[0x34+i]=rom[i*8192:(i+1)*8192]
    mp=list(ram[0x580:0x588]);idx=0
    blank_reads=0
    for i,n in enumerate(mp):m[i*8192:(i+1)*8192]=banks[n]
    def out(port,v):
        nonlocal idx
        if port&255==0xb4:idx=v&7
        elif port&255==0xb5:
            banks[mp[idx]]=bytes(m[idx*8192:(idx+1)*8192]);mp[idx]=v;m[idx*8192:(idx+1)*8192]=banks[v];idx=(idx+1)&7
    def inp(port):
        nonlocal idx,blank_reads
        if port&255==0xb5:v=mp[idx];idx=(idx+1)&7;return v
        if port&255 in (0xBD,0xF4,0xF5,0xF6,0xF7):
            blank_reads+=1
            return 0x83 if blank_reads%64<32 else 0
        return 3
    c.set_output_callback(out);c.set_input_callback(inp)
    m[0x570:0x578]=m[0x580:0x588]
    m[0x59e:0x5a0]=struct.pack('<H',0x201)
    import re
    labels={n:int(v,16) for n,v in re.findall(r'^(\S+)\s+EQU\s+0([0-9A-F]+)H',Path('build/MZFILER.lst').read_text(),re.M)}
    def put(name,b):
        a=labels[name];m[a:a+len(b)]=b
    b=bytearray(Path('build/MZFILER.bin').read_bytes())
    if before:
        pattern=bytes([0x21])+struct.pack('<H',labels['src_path'])+bytes([0xCD])+struct.pack('<H',labels['select_path'])
        start=labels['delete_item_unlocked']-labels['load_entry']
        offset=b.index(pattern,start)
        b[offset:offset+6]=bytes(6)
    origin=labels['load_entry']
    m[origin:origin+len(b)]=b
    m[labels['work_area']:labels['data_end']]=bytes(labels['data_end']-labels['work_area'])
    m[0x578:0x580]=m[0x580:0x588]
    disk=Disk();d=disk.mkdir('TEST')
    if variant=='files':disk.add('ONE',b'hello',3,d)
    if variant in ('tron-gload','tron-256'):
        mode=0x20 if variant=='tron-256' else 0x10
        header=b'graphic data 000'+struct.pack('<4HB',0,0,8,1,mode)
        image=header.ljust(256,b'\0')+b'\x81\x42\x24\x18'
        disk.add('IMAGE',image.ljust(512,b'\0'),4,d)
    if variant=='tron-compressed':
        # Mode 11h, origin (0,0), 8 by 1 dot, one literal per plane.
        image=bytes.fromhex('11000000010001 FE81 FE42 FE24 FE18')
        disk.add('IMAGE',image.ljust(256,b'\0'),4,d)
    if variant=='nested':
        ch=disk.mkdir('CHILD',d);disk.add('ONE',b'hello',3,ch)
    if variant=='bsd-copy':
        payload=bytes(range(256))*35+b'\x1a\x00\r\n'
        source=disk.add('SOURCE',payload,3,d)
    raw=bytearray(disk.finish())
    # BASIC's directory header keeps a child count at offset 16h.
    # Seed it for synthetic directories so DELET can decrement it correctly.
    for sec,slots in disk.next_slot.items():
        if sec!=16:raw[sec*256+22]=slots-3
    if variant=='tron-compressed':raw[d*256+96+18]|=2
    put('item',raw[16*256+32:16*256+64]);put('src_path',device.encode('ascii')+b':/\0');put('dst_path',b'FD1:/\0');put('operation',b'\x02')
    put('io_sp',struct.pack('<H',0x1fe0));put('io_resume',struct.pack('<H',0x201));m[0x59e:0x5a0]=struct.pack('<H',labels['io_error'])
    c.sp=0x1fe0;m[c.sp:c.sp+2]=struct.pack('<H',0x200);c.pc=labels['delete_item']
    for x in [0x200,0x201,0x63ff,0x6402,0xac,0x18]:c.set_breakpoint(x)
    reads=0;hist=[];screens=[];drivers={0x63ff:'r',0x6402:'w'}
    text_index=0
    text_registers=bytearray(16)
    map_output=out
    def capture_output(port,value):
        nonlocal text_index
        if port&255==0xF4:
            text_index=value
        elif port&255==0xF5 and text_index<len(text_registers):
            text_registers[text_index]=value
        map_output(port,value)
    c.set_output_callback(capture_output)
    services=[]
    tron_path=None
    def execute():
        nonlocal reads,tron_path
        for i in range(4000):
            c.ticks_to_stop=100000;c.run();hist.append(c.pc)
            if c.pc in (0x200,0x201,0xac):break
            if variant.startswith('tron-') and c.pc==0x7000:
                assert mp[3]==7 and c.af&0x40==0
                assert text_registers[7]==text_registers[8], list(text_registers)
                tron_path=bytes(m[c.de:c.de+c.b])
                c.clear_breakpoint(c.pc)
                continue
            if c.pc==labels['event_loop']:
                break
            if c.pc==0x18:
                ret=int.from_bytes(m[c.sp:c.sp+2],'little');svc=m[ret]
                services.append((ret,svc,c.a))
                for addr,kind in [(int.from_bytes(m[0x85b:0x85d],'little'),'r'),(int.from_bytes(m[0x85d:0x85f],'little'),'w')]:
                    if addr and addr not in drivers:drivers[addr]=kind;c.set_breakpoint(addr)
                if variant=='mkdir' and svc==0x0C:
                    name='新規'.encode('cp932')+b'\r'
                    m[0xA01:0xA01+len(name)]=name
                    c.de=0xA01
                    c.af &= 0xff00
                    c.pc=ret+1;c.sp+=2
                elif svc in (0x03,0x0d,0x64,0x65,0x66,0x6b,0x6f,0x70):
                    if svc==0x0d:
                        if variant.startswith('tron-'):
                            assert text_registers[7]==text_registers[8], list(text_registers)
                        if variant=='tron-256':
                            assert m[0xCED]==0x20, (m[0xCED],m[0x5E8])
                        c.bc=ord('Y')<<8
                    if svc==0x65:
                        screens.append(bytes(m[c.de:c.de+200]).split(b'\0')[0])
                    c.pc=ret+1;c.sp+=2
                else:
                    c.clear_breakpoint(0x18);c.ticks_to_stop=10;c.run();c.set_breakpoint(0x18)
                continue
            if c.pc in drivers:
                reads+=1
                assert c.de<=8192 and c.bc*256+c.de<=len(raw), 'invalid sector transfer'
                if drivers[c.pc]=='r':m[c.hl:c.hl+c.de]=raw[c.bc*256:c.bc*256+c.de]
                else:raw[c.bc*256:c.bc*256+c.de]=m[c.hl:c.hl+c.de]
                c.af &= 0xff00;c.pc=int.from_bytes(m[c.sp:c.sp+2],'little');c.sp+=2
        else:raise AssertionError(f'IOCS timeout at {c.pc:04X}')

    if variant=='mkdir':
        put('panel_right',device.encode('ascii')+b':/TEST/\0')
        put('panel_left',device.encode('ascii')+b':/\0')
        put('active',b'\1')
        put('ui_sp',struct.pack('<H',0x1fe0))
        c.pc=labels['dispatch_key'];c.bc=ord('K')<<8
        c.set_breakpoint(labels['event_loop'])
        execute()
        expected='新規'.encode('cp932')
        listing=raw[d*256:(d+8)*256]
        assert c.pc==labels['event_loop'],(hex(c.pc),hex(c.a),services[-10:])
        assert any(listing[i]==15 and listing[i+1:i+18].split(b'\r')[0]==expected
                   for i in range(0,len(listing),32)), (device,services[-20:],screens)
        assert m[labels['panel_right']+256]==1
        print(f'OK {device}: K creates a Japanese directory inside the active right pane')
        return

    if variant=='bsd-copy':
        put('transfer_item',source)
        put('src_file',device.encode('ascii')+b':/TEST/SOURCE\0')
        put('src_path',device.encode('ascii')+b':/TEST/\0')
        put('dst_path',device.encode('ascii')+b':/\0')
        put('temp_file',device.encode('ascii')+b':/COPIED\0')
        c.pc=labels['copy_file_data']
        execute()
        assert c.pc==0x200,(hex(c.pc),hex(c.a),services[-8:])
        copied=next(raw[i:i+32] for i in range(4096,6144,32)
                    if raw[i:i+8]==b'\x03COPIED\r')
        length=struct.unpack_from('<H',copied,20)[0]
        sector=struct.unpack_from('<H',copied,30)[0]
        result=bytearray()
        while len(result)<length and sector:
            result+=raw[sector*256:sector*256+254]
            sector=struct.unpack_from('<H',raw,sector*256+254)[0]
        assert length==len(payload) and result[:length]==payload and not sector
        calls=[svc for _,svc,_ in services]
        assert calls.count(0x37)==(len(payload)+253)//254
        assert 0x26 not in calls and 0x27 not in calls
        print(f'OK {device}: binary BSD {length} bytes, {calls.count(0x37)} PRSTR calls')
        return

    if variant.startswith('tron-'):
        put('panel_left',device.encode('ascii')+b':/TEST/\0')
        m[labels['panel_left']+256]=1
        m[0xA000:0xA020]=raw[d*256+96:d*256+128]
        m[0xCED]=0x10
        m[0xCEF:0xCF1]=struct.pack('<H',40)
        m[0xD25:0xD29]=struct.pack('<HH',319,199)
        put('basic_tron_map',bytes([ram[0x572]]))
        c.pc=labels['dispatch_key'];c.bc=0x0D00
        c.set_breakpoint(0x7000);c.set_breakpoint(labels['event_loop'])
        original_mapping=mp.copy()
        execute()
        assert tron_path==device.encode('ascii')+b':/TEST/IMAGE',(tron_path,screens)
        assert c.pc==labels['event_loop'] and mp==original_mapping,(c.pc,c.a,mp,original_mapping,services[-20:])
        assert sum(svc==0x0D for _,svc,_ in services)==1
        assert text_registers[8]-text_registers[7]==80, list(text_registers)
        if variant.startswith('tron-gload'):
            assert banks[0x30][0]==0xFF
        elif variant=='tron-256':
            assert m[0xCED]==0x10 and bytes(m[0x5E8:0x5EA])==bytes((79,24))
        else:
            assert [banks[bank][0] for bank in (0x20,0x22,0x24,0x26)]==[0x81,0x42,0x24,0x18]
        print(f'OK {device}: Enter -> real TRON with {tron_path!r}; {variant} wrote graphics RAM')
        return

    if variant.startswith('quit-'):
        # Build the subdirectory using actual MKDIR so PWD sees the
        # native directory-management records rather than a simplified fixture.
        raw[:]=Disk().finish()
        name=(device+':/TEST').encode('ascii')
        m[0xC740:0xC740+len(name)]=name
        probe=bytes([0x11,0x40,0xC7,0x06,len(name),0xDF,0x2D,0xDF,0x2B,0xC9])
        m[0xC700:0xC700+len(probe)]=probe
        c.pc=0xC700;c.sp=0x1FE0
        m[c.sp:c.sp+2]=struct.pack('<H',0x200)
        execute()
        assert c.pc==0x200, f'MKDIR failed: {c.pc:04X}/{c.a:02X}'
        shift = variant == 'quit-shift'
        put('panel_left',device.encode('ascii')+b':/TEST/\0')
        other_device='EMM' if device=='FD2' else 'FD2'
        put('panel_right',other_device.encode('ascii')+b':/\0')
        put('active',b'\0')
        # A fake caller frame is sufficient here; lifecycle cleanup is
        # independently tested by test_machine.py's complete start/Q run.
        put('basic_sp',struct.pack('<H',0x1E00))
        m[0x1E00:0x1E0C]=bytes(12)
        m[0x1E0C:0x1E0E]=struct.pack('<H',0x200)
        c.sp=0x1FE0
        m[c.sp:c.sp+2]=struct.pack('<H',0x200)
        c.pc=labels['select_path']
        c.hl=labels['panel_left']
        execute()
        assert c.pc==0x200
        c.sp=0x1FE0
        m[c.sp:c.sp+2]=struct.pack('<H',0x200)
        if not shift:
            # Native PWD yields DEV:TEST. Check that initialization
            # retains that non-root path before changing to another drive.
            c.pc=labels['initial_paths']
            execute()
            assert c.pc==0x200
            assert bytes(m[labels['original_path']:labels['original_path']+192]).split(b'\0',1)[0] == device.encode()+b':/TEST/'
        put('panel_right',other_device.encode()+b':/\0')
        c.sp=0x1FE0
        m[c.sp:c.sp+2]=struct.pack('<H',0x200)
        c.pc=labels['select_path'];c.hl=labels['panel_right']
        execute()
        assert c.pc==0x200
        c.sp=0x1FE0
        m[c.sp:c.sp+2]=struct.pack('<H',0x200)
        c.pc=labels['dispatch_key'];c.bc=(ord('Q')<<8)|(4 if shift else 0)
        execute()
        assert c.pc==0x200
        m[0xC700:0xC703]=bytes.fromhex('df2ac9')  # real PWD
        c.pc=0xC700;c.sp=0x1FE0
        m[c.sp:c.sp+2]=struct.pack('<H',0x200)
        execute()
        assert c.pc==0x200
        cwd=bytes(m[c.de:c.de+c.b]).decode('cp932').rstrip('/')
        expected=device+':TEST'
        assert cwd==expected,(cwd,expected)
        print(f'OK {device}: {variant}, real PWD={cwd}')
        return
    execute()
    if before:
        assert c.pc==0xAC and c.a==0xAB, (c.pc,c.a)
        assert raw[16*256+32]==15
    else:
        assert c.pc==0x200, f'IOCS failed at {c.pc:04X}, code={c.a:02X}'
        assert raw[16*256+32]==0, 'directory was not removed'
    print(f"OK {device}: {variant}, {'before: IOCS AB reproduced' if before else 'deleted'}, {reads} transfers")

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ram',type=Path,required=True)
    parser.add_argument('--rom',type=Path,default=Path('参考/Emulator/IPL.ROM'))
    args=parser.parse_args()
    for device in ('FD2','EMM'):
        verify(args.ram,args.rom,device,'empty',before=True)
        for variant in ('empty','files','nested','quit-restore','quit-shift','mkdir'):
            verify(args.ram,args.rom,device,variant)
    verify(args.ram,args.rom,'FD2','tron-gload')
    verify(args.ram,args.rom,'FD2','tron-compressed')
    verify(args.ram,args.rom,'FD2','tron-256')
    verify(args.ram,args.rom,'FD2','bsd-copy')
    verify(args.ram,args.rom,'EMM','bsd-copy')
