"""Run the real ARGO manager and IOCS using a private BASIC-M25 snapshot.

No disk or vendor image is modified. Disk transfer and keyboard boundaries
are simulated. SYSLOADER's packed record is reproduced from the file header;
this is not a replacement for booting the generated D88 in Emuz.
"""
from pathlib import Path
import argparse
import re
import struct
import sys
sys.path.insert(0,'tmp/testdeps')
import z80
from build import Disk
from build_argo import relocate


def verify(path, shift=False, argo_key=False, escape=False, base=None, copy=0, tron=False):
    ram=bytearray(path.read_bytes());rom=Path('参考/Emulator/IPL.ROM').read_bytes()
    banks={i:bytearray(ram[i*8192:(i+1)*8192]) for i in range(32)}
    banks.update({i:bytearray(8192) for i in range(32,64)})
    banks.update({0x34+i:bytearray(rom[i*8192:(i+1)*8192]) for i in range(4)})
    image=Path('build/algo TwinFiler.ARGO').read_bytes()
    start=struct.unpack_from('<H',image,15)[0]
    body=image[start:]
    records=[struct.unpack_from('<H',image,i)[0] for i in range(256,start,4)]
    # Native manager is resident at F4E0, using physical blocks 1E/1F.
    assert banks[31][0x14E0:0x14E7]==bytes.fromhex('32dcfaf5cdc4fa')
    base=0xF4E0-len(body) if base is None else base
    record=0xF4E0-73 if base is not None and base<0xC000 else base-73
    # The loader supplies mappings for the resident pages below MM6.
    packed=bytearray(73)
    packed[0]=image[0]
    struct.pack_into('<H',packed,1,base+1)
    packed[6:13]=image[8:15]
    for page in range(base//8192,6):
        packed[6+page]=28+page-4
        ram[0x540+28+page-4]=0xD2
        banks[0][0x540+28+page-4]=0xD2
    packed[13:73]=image[196:256]
    high=banks[28]+banks[29]+banks[30]+banks[31]
    high[record-0x8000:record+73-0x8000]=packed
    high[base-0x8000:base+len(body)-0x8000]=relocate(body,records,base)
    struct.pack_into('<H',high,0xFFE2-0x8000,record)
    for i in range(4):
        banks[28+i]=high[i*8192:(i+1)*8192]
    labels={n:int(v,16)+base for n,v in re.findall(r'^(\S+)\s+EQU\s+0([0-9A-F]+)H',
                                                Path('build/ARGO-body.lst').read_text(),re.M)}
    cpu=z80.Z80Machine();mem=cpu.memory
    mapping=list(ram[0x580:0x588]);selected=0;blank=0
    for i,n in enumerate(mapping):mem[i*8192:(i+1)*8192]=banks[n]
    def output(port,value):
        nonlocal selected
        if port&255==0xB4:selected=value&7
        elif port&255==0xB5:
            p=selected*8192
            banks[mapping[selected]]=bytearray(mem[p:p+8192])
            mapping[selected]=value;mem[p:p+8192]=banks[value]
            selected=(selected+1)&7
    def input_port(port):
        nonlocal selected,blank
        if port&255==0xB5:
            v=mapping[selected];selected=(selected+1)&7;return v
        if port&255==0xBD:return 0xFF
        blank+=1
        return 0xFF if blank%64<32 else 0
    cpu.set_output_callback(output);cpu.set_input_callback(input_port)
    original_table=bytes(mem[0x540:0x570])
    original_maps=bytes(mem[0x570:0x588])
    payload=bytes(range(256))*35
    disk=Disk();disk.add('PROBE',b'contents',3)
    if copy:
        if copy==4:payload+=bytes(32)  # Exercise the partial final BRD sector.
        disk.add('COPYME',payload,copy)
    if tron:
        header=b'graphic data 000'+struct.pack('<4HB',0,0,8,1,0x10)
        disk.add('IMAGE',header.ljust(256,b'\0')+bytes(256),4)
    raw=bytearray(disk.finish())
    drivers={0x63FF:'r',0x6402:'w'}
    # Keep a real BSD input file open across the interruption. Read one
    # byte before ARGO, then continue from that position afterwards.
    name=b'FD2:/PROBE'
    mem[0xC780:0xC780+len(name)]=name
    save_pwd=lambda target,length: bytes.fromhex('df2a78')+bytes([0x32,length,0xC7])+bytes.fromhex('eb11')+struct.pack('<H',target)+bytes.fromhex('480600edb0')
    directory=b'FD2:/TEST'
    mem[0xC7A0:0xC7A0+len(directory)]=directory
    mem[0xC7A0+len(directory)]=ord('/')
    select_dir=bytes([0x11,0xA0,0xC7,0x06,len(directory)+1,0xDF,0x2C,0xDF,0x3A])
    prelude=bytes([0x11,0xA0,0xC7,0x06,len(directory),0xDF,0x2D,0xDF,0x2B,
                   0x11,0x80,0xC7,0x06,len(name),0xDF,0x2D])+bytes.fromhex(
        '3e01110001df333e01df2edf273290c7')+select_dir+save_pwd(0xC800,0x92)+bytes.fromhex(
        '3e01df1a3e01df2edf273291c7')+save_pwd(0xC900,0x93)+bytes([0xC9])
    mem[0xC700:0xC700+len(prelude)]=prelude
    cpu.pc=0xC700;cpu.sp=0x1FE0
    mem[cpu.sp:cpu.sp+2]=struct.pack('<H',0x200)
    for p in (0x18,0x200,0xAC,*drivers,labels['argo_invoke'],labels['start'],labels['argo_return']):cpu.set_breakpoint(p)
    sequence=b'LCQ' if copy else b'L\r Q' if tron else b'L\x98' if argo_key else b'L\x95' if escape else b'LQ'
    entered=started=False;history=[];services=[];keys=iter(sequence);common_before=None;bank_before=None
    exit_output=[]
    for _ in range(30000):
        cpu.ticks_to_stop=100000;cpu.run();history.append(cpu.pc)
        if cpu.pc==0x200:break
        if cpu.pc==0xAC:raise AssertionError(f'Unhandled IOCS error {cpu.a:02X}')
        if cpu.pc==labels['argo_return']:
            expected_common=bytearray(common_before[0x800:0x1800])
            if shift:expected_common[0x42]=mem[0x842]
            assert bytes(mem[0x800:0x1800])==expected_common
            if argo_key:assert mem[0x6a2]&0x80==0
            assert mapping[1]==1
            if not shift:assert bytes(mem[0x2000:0x3000])==bank_before[1][:4096]
            cpu.clear_breakpoint(cpu.pc)
            continue
        if cpu.pc in (labels['argo_invoke'],labels['start']):
            if cpu.pc==labels['argo_invoke']:
                common_before=bytes(mem[:8192])
                bank_before={n:bytes(mem[mapping.index(n)*8192:(mapping.index(n)+1)*8192]) if n in mapping else bytes(banks[n]) for n in range(8)}
            entered=True
            started |= cpu.pc==labels['start']
            cpu.clear_breakpoint(cpu.pc)
            continue
        if cpu.pc==0x18:
            ret=int.from_bytes(mem[cpu.sp:cpu.sp+2],'little');svc=mem[ret];services.append(svc)
            if svc==0x65 and cpu.de==labels['exit_name']:
                exit_output.append(bytes(mem[cpu.de:cpu.de+208]).split(b'\0',1)[0])
            for addr,kind in ((int.from_bytes(mem[0x85B:0x85D],'little'),'r'),
                              (int.from_bytes(mem[0x85D:0x85F],'little'),'w')):
                if addr and addr not in drivers:drivers[addr]=kind;cpu.set_breakpoint(addr)
            if 0x48 <= svc < 0x64:
                # Graphics view/page I/O is outside this file-state probe.
                # Retain its work areas, and skip the hardware sync wait.
                cpu.pc=ret+1;cpu.sp+=2
            elif svc==0x0C:
                value=b'FD1:/TEST/\r'
                if escape or tron or (copy and mem[labels['operation']]!=1):
                    value=b'FD1:/\r'
                mem[0xA01:0xA01+len(value)]=value
                cpu.de=0xA01;cpu.af&=0xFF00
                cpu.pc=ret+1;cpu.sp+=2
            elif svc==0x0D:
                waiting=cpu.a==1
                key=next(keys,ord('Q')) if waiting else 0
                modifiers=0x84 if key==0x98 else 0x80 if key==0x95 else 4 if shift and key==ord('Q') else 0
                if key==0x98:
                    mem[0x6a2]|=0x80
                    mem[0xed0]|=0x40
                cpu.bc=(key<<8)|modifiers
                cpu.af=(cpu.af&0xFF00)|(0 if waiting else 0x40)
                cpu.pc=ret+1;cpu.sp+=2
            else:
                cpu.clear_breakpoint(0x18);cpu.ticks_to_stop=10;cpu.run();cpu.set_breakpoint(0x18)
        elif cpu.pc in drivers:
            assert cpu.de<=8192 and cpu.bc*256+cpu.de<=len(raw)
            if drivers[cpu.pc]=='r':mem[cpu.hl:cpu.hl+cpu.de]=raw[cpu.bc*256:cpu.bc*256+cpu.de]
            else:raw[cpu.bc*256:cpu.bc*256+cpu.de]=mem[cpu.hl:cpu.hl+cpu.de]
            cpu.af&=0xFF00;cpu.pc=int.from_bytes(mem[cpu.sp:cpu.sp+2],'little');cpu.sp+=2
    else:raise AssertionError(f'Timeout {cpu.pc:04X}; recent={history[-12:]}; services={services[-20:]}; code={bytes(mem[cpu.pc-12:cpu.pc+20]).hex()}')
    assert entered and started,(entered,started,services)
    assert bytes(mem[0xC790:0xC792])==b'co', bytes(mem[0xC790:0xC792])
    before=bytes(mem[0xC800:0xC800+mem[0xC792]])
    after=bytes(mem[0xC900:0xC900+mem[0xC793]])
    assert before==b'FD2:TEST' and after==(b'FD1:TEST' if shift else before),(before,after)
    assert cpu.sp==0x1FE2
    assert bytes(mem[0x540:0x570])==original_table
    assert bytes(mem[0x570:0x588])==original_maps
    if escape:assert exit_output==[b'FD1:/PROBE'],exit_output
    if tron:
        assert banks[0x30][0]==0xFF and 0x40 in services
        print(f'OK TRON at {base:04X}: graphics written and original banks restored')
    if copy:
        directory_entry=next(raw[p:p+32] for p in range(4096,6144,32)
                             if raw[p:p+6]==b'\x0fTEST\r')
        directory_start=256*struct.unpack_from('<H',directory_entry,30)[0]
        e=next(raw[p:p+32] for p in range(directory_start,directory_start+2048,32)
               if raw[p:p+8]==bytes([copy])+b'COPYME\r')
        size,=struct.unpack_from('<H',e,20)
        sector,=struct.unpack_from('<H',e,30)
        result=bytearray()
        if copy==3:
            while len(result)<size and sector:
                result+=raw[sector*256:sector*256+254]
                sector,=struct.unpack_from('<H',raw,sector*256+254)
            assert not sector
        elif copy==4:
            size*=32
            for offset in range(0,size,4096):
                block,=struct.unpack_from('<H',raw,sector*256+offset//2048)
                result+=raw[block*256:block*256+4096]
        else:
            result=raw[sector*256:sector*256+size]
        assert size==len(payload) and result[:size]==payload
        print(f'OK {["","OBJ","BTX","BSD","BRD"][copy]} copy at {base:04X}: {size} bytes equal')
    key='ARGO' if argo_key else 'ESC' if escape else 'SHIFT+Q' if shift else 'Q'
    print(f'OK real RST18/1A -> algo manager -> filer at {base:04X} -> {key}; maps/blocks restored; open BSD read position retained; cwd={before!r} -> {after!r}')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--ram',type=Path,required=True)
    args=p.parse_args()
    verify(args.ram)
    verify(args.ram,shift=True)
    verify(args.ram,argo_key=True)
    verify(args.ram,escape=True)
    verify(args.ram,base=0xA100,copy=3)
    verify(args.ram,base=0x8100,copy=3)
    verify(args.ram,base=0xA100,tron=True)
    for base in (0x9F00,0xBF00):
        for kind in (1,2,3,4):
            verify(args.ram,base=base,copy=kind)
