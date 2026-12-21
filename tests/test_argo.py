"""Native ARGO format and adapter tests; no vendor images are embedded."""
from pathlib import Path
import re
import struct
import unittest
from test_machine import Machine, IOCS, ROOT, NonLocalIOCS
import test_machine as machine_tests
from test_disk import decode_mz2500_d88
from build_argo import relocate
from install_argo import install


class ArgoTests(unittest.TestCase):
    def setUp(self):
        self.image = (ROOT/'build/algo TwinFiler.ARGO').read_bytes()
        end = struct.unpack_from('<H',self.image,15)[0]
        self.records = [struct.unpack_from('<H',self.image,i)[0] for i in range(256,end,4)]
        self.body = self.image[end:]
        self.labels = {n:int(v,16) for n,v in re.findall(r'^(\S+)\s+EQU\s+0([0-9A-F]+)H',
                    (ROOT/'build/ARGO-body.lst').read_text(),re.M)}

    def machine(self, base=0xC600):
        m=Machine()
        m.cpu.clear_breakpoint(m.at('screen_block_copy'))
        m.labels={name:value+base if value<=self.labels['data_end'] else value
                  for name,value in self.labels.items()}
        # Only address labels move; numeric EQU constants do not.
        for name in ('PCOUNT','PCURSOR','PTOP','PFREE','PERROR','PATHMAX','ROWS','COPYBUF','DIRBUF','MLMD'):
            m.labels[name]=self.labels[name]
        m.mem[base:base+len(self.body)]=relocate(self.body,self.records,base)
        m.cpu.set_breakpoint(m.at('screen_block_copy'))
        m.mem[0x560:0x564]=bytes([0x40]*4)
        return m

    def banked_windows(self,m):
        result=machine_tests.MachineTests().banked_work_and_copy_windows(m)
        mapping,_,_,switch=result
        mapping[1]=1  # The ARGO header supplies the standard device-work bank.
        io=m.io
        def service(svc):
            io(svc)
            if svc==0x7C:switch(5,m.mem[0x57D])
            if svc==0x3A:m.mem[0x2392]^=1
        m.io=service
        return result

    def test_header_and_native_relocation_records(self):
        self.assertEqual(self.image[196:256],(ROOT/'src/assets/twinfiler-m25-icon.bin').read_bytes())
        self.assertEqual(self.image[0],0x40)
        self.assertEqual(struct.unpack_from('<HH',self.image,1),(0,1))
        self.assertEqual(self.image[8:15],bytes([255,1,255,255,255,255,255]))
        self.assertEqual(self.body[0:2],b'\xC9\xC3')
        patch_start = self.labels['data_end']
        self.assertEqual(struct.unpack_from('<H',self.body,patch_start)[0],len(self.body)-1)
        self.assertEqual(self.body[-2:],b'\xFF\xFF')
        for i,offset in enumerate(self.records):
            value=struct.unpack_from('<H',self.image,258+i*4)[0]
            self.assertEqual(value,int.from_bytes(self.body[offset:offset+2],'little'))

    def test_adapter_restores_context_maps_registers_and_allocations(self):
        for free in range(5):
            with self.subTest(free=free):
                m=self.machine()
                io=IOCS(m)
                mapping,originals,_,_=self.banked_windows(m)
                m.mem[0x560:0x564]=bytes([0x40])*free+bytes(4-free)
                saved=bytes(m.mem[0x800:0x1800])
                devices=bytes(m.mem[0x2000:0x3000])
                table=bytes(m.mem[0x540:0x570])
                maps=bytes(m.mem[0x570:0x588])
                io.answers.append(ord('Q'))
                regs=dict(af=0xA1C4,bc=0x1267,de=0x98BA,hl=0xEFEF,ix=0x2626,iy=0x4242)
                m.run('argo_invoke',**regs)
                self.assertEqual(m.cpu.sp,0x1FE2)
                self.assertEqual(bytes(m.mem[0x800:0x1800]),saved)
                self.assertEqual(bytes(m.mem[0x2000:0x3000]),devices)
                self.assertEqual(bytes(m.mem[0x540:0x570]),table)
                self.assertEqual(bytes(m.mem[0x570:0x588]),maps)
                self.assertEqual(mapping,[0,1,9,10,11,18,17,15])
                for reg,value in regs.items():self.assertEqual(getattr(m.cpu,reg),value,reg)
                for i in (4,5):self.assertEqual(bytes(m.mem[i*8192:(i+1)*8192]),originals[i])

    def test_reserved_logical_unit_is_never_closed(self):
        for unit in (0x80,0x81):
            m=self.machine();io=IOCS(m)
            self.banked_windows(m)
            io.units[unit]=dict(mode='r',payload=b'caller',offset=2)
            original=io.units[unit].copy()
            m.run('argo_invoke')
            self.assertEqual(io.units[unit],original)
            self.assertNotIn(0x38,io.calls)
            self.assertNotIn(0x39,io.calls)
            self.assertEqual(m.mem[0x560],0x40)

    def test_copy_uses_separate_bank_without_overwriting_saved_context(self):
        m=self.machine();io=IOCS(m)
        mapping,_,_,_=self.banked_windows(m)
        io.disks['FD1'].add('FILE',bytes(range(256))*40,3)
        saved=bytes(m.mem[0x800:0x1800]);table=bytes(m.mem[0x540:0x570])
        io.answers.extend(b'CQ')
        first=[True]
        service=m.io
        def keyboard(svc):
            if svc==0x0D and m.cpu.a&1 and first[0]:
                first[0]=False
                m.cstr('panel_right','FD2:/')
            service(svc)
        m.io=keyboard
        m.run('argo_invoke')
        self.assertEqual(io.payload('FD2:/FILE'),bytes(range(256))*40)
        self.assertEqual(bytes(m.mem[0x800:0x1800]),saved)
        self.assertEqual(bytes(m.mem[0x540:0x570]),table)
        self.assertEqual(mapping,[0,1,9,10,11,18,17,15])

    def test_three_page_placement_selects_the_only_unused_page(self):
        for base, page in ((0x9F00,7),(0xBF00,4)):
            with self.subTest(base=base):
                m=self.machine(base)
                m.run('argo_select_window')
                self.assertFalse(m.cpu.af & 1)
                self.assertEqual(m.mem[m.at('argo_work_delta')],(page-5)&255)

    def test_copy_error_returns_with_caller_context_intact(self):
        m=self.machine();io=IOCS(m)
        mapping,_,_,_=self.banked_windows(m)
        io.disks['FD1'].add('FILE',b'contents'*200,3)
        saved=bytes(m.mem[0x800:0x1800]);devices=bytes(m.mem[0x2000:0x3000])
        table=bytes(m.mem[0x540:0x570])
        io.answers.extend(b'CkQ')
        service=m.io;first=[True];failed=[False]
        def keyboard(svc):
            if svc==0x0D and m.cpu.a&1 and first[0]:
                first[0]=False;m.cstr('panel_right','FD2:/')
            if svc==0x7C and m.cpu.hl==m.at('DATA') and not failed[0]:
                failed[0]=True;m.cpu.a=0x82
                raise NonLocalIOCS(0x82)
            service(svc)
        m.io=keyboard
        m.run('argo_invoke')
        self.assertTrue(failed[0])
        self.assertEqual(bytes(m.mem[0x800:0x1800]),saved)
        self.assertEqual(bytes(m.mem[0x2000:0x3000]),devices)
        self.assertEqual(bytes(m.mem[0x540:0x570]),table)
        self.assertEqual(mapping,[0,1,9,10,11,18,17,15])

    def test_installer_rejects_invalid_argo_before_creating_a_disk(self):
        for malformed in (b'',bytes(256),self.image[:257]):
            with self.assertRaisesRegex(ValueError,'ARGO'):
                install(b'',malformed)

    def test_filer_only_disables_others_without_removing_their_files(self):
        original=(ROOT/'参考/Emulator/BASIC-M25 (6Z002).D88').read_bytes()
        normal=decode_mz2500_d88(install(original,self.image,m25_only=True))
        lean=decode_mz2500_d88(install(original,self.image,m25_only=True,filer_only=True))
        self.assertEqual(normal[:25*256],lean[:25*256])
        self.assertEqual(normal[26*256:],lean[26*256:])
        for i in range(1,10):
            pos=25*256+20+i*18
            self.assertEqual(lean[pos],normal[pos]&0x7F)
            self.assertEqual(lean[pos+1:pos+18],normal[pos+1:pos+18])

    def test_installer_changes_only_copy_and_preserves_m25(self):
        original=(ROOT/'参考/Emulator/BASIC-M25 (6Z002).D88').read_bytes()
        with self.assertRaisesRegex(ValueError,'contiguous'):
            install(original,self.image)
        result=install(original,self.image,m25_only=True)
        before=decode_mz2500_d88(original);after=decode_mz2500_d88(result)
        self.assertEqual(before[:15*256],after[:15*256])
        self.assertEqual(after[25*256+20:25*256+38],b'\xC0algo TwinFiler'+b'\r'*3)
        self.assertEqual(after[25*256+38:25*256+200],before[25*256+20:25*256+182])
        for slot in (1,8):
            e=before[4096+slot*32:4096+(slot+1)*32]
            size=struct.unpack_from('<H',e,20)[0];sec=struct.unpack_from('<H',e,30)[0]
            self.assertEqual(after[sec*256:sec*256+size],before[sec*256:sec*256+size])
        e=after[4096+2*32:4096+3*32]
        self.assertEqual(e[1:16],b'algo TwinFiler\r')
        sec=struct.unpack_from('<H',e,30)[0]
        self.assertEqual(after[sec*256:sec*256+len(self.image)],self.image)
        with self.assertRaisesRegex(ValueError,'already registered'):
            install(result,self.image)


if __name__=='__main__':
    unittest.main(verbosity=2)
