"""Build test-only entries that copy synthetic TEST from FD2 to FD3 or EMM.

Mount build/FILER.d88 (synthetic TEST source) in FD2, the generated empty
target in FD3, and the generated smoke disk in FD4. BLOAD "4:SMOKE", then
CALL &H4006. CALL &H4009 uses EMM instead. Existing TEST is never overwritten.
Only the harness-owned LU80h/81h are closed if a previous probe left them open;
do that with the interrupted target still mounted before changing disks.
This is an integration probe for the real IOCS, not a mock test.
"""
from pathlib import Path
import subprocess
from build import ROOT, BUILD, Disk, d88

SMOKE = '''
test_smoke:
        PUSH HL
        LD HL,smoke_target
        JP smoke_choose
test_emm:
        PUSH HL
        LD HL,smoke_emm
smoke_choose:
        LD (smoke_choice),HL
        POP HL
        PUSH AF
        PUSH BC
        PUSH DE
        PUSH HL
        PUSH IX
        PUSH IY
        LD (basic_sp),SP
        LD HL,0578h
        LD DE,saved_map
        LD BC,8
        LDIR
        LD HL,0580h
        LD DE,0578h
        LD BC,8
        LDIR
        ; Recover only this harness's two units after a prior non-local
        ; IOCS error. Closing commits a partial temporary file; never kill.
        LD A,80h
        SVC 2Eh
        JP C,smoke_close_target
        LD A,80h
        LD B,0FFh
        SVC 38h
smoke_close_target:
        LD A,81h
        SVC 2Eh
        JP C,smoke_units_ready
        LD HL,smoke_interrupted_parent
        CALL select_path
        LD A,81h
        LD B,0FFh
        SVC 38h
smoke_units_ready:
        LD A,1
        LD (running),A
        LD (operation),A
        LD (depth),A
        LD (ui_sp),SP
        LD HL,initial_left
        LD DE,panel_left
        CALL str_copy
        LD HL,smoke_source
        LD DE,panel_right
        CALL str_copy
        CALL io_install
        CALL work_buffer_acquire
        JP C,smoke_no_memory
        CALL screen_capture
        JP C,smoke_no_memory
        CALL screen_init
        LD A,1
        LD (0400Ch),A
        LD HL,smoke_source
        LD DE,src_path
        CALL str_copy
        LD HL,(smoke_choice)
        LD DE,dst_path
        CALL str_copy
        LD HL,smoke_name
        LD DE,target_name
        CALL str_copy
        ; Never enter an overwrite prompt or alter an existing TEST.
        LD HL,dst_path
        CALL read_directory
        CALL find_name
        JP NZ,smoke_exists
        LD HL,src_path
        CALL read_directory
        CALL find_name
        JP Z,smoke_missing
        LD DE,item
        LD BC,32
        LDIR
        LD A,2
        LD (0400Ch),A
        CALL copy_item
        LD A,3
        JP smoke_done
smoke_no_memory:
        LD A,82h
        JP smoke_done
smoke_exists:
        LD A,80h
        JP smoke_done
smoke_missing:
        LD A,81h
smoke_done:
        LD (0400Ch),A
        CALL emergency_cleanup
        LD SP,(basic_sp)
        POP IY
        POP IX
        POP HL
        POP DE
        POP BC
        POP AF
        RET
smoke_source: DB "FD2:/",0
smoke_interrupted_parent: DB "FD3:/TEST/",0
smoke_target: DB "FD3:/",0
smoke_emm: DB "EMM:/",0
smoke_name: DB "TEST",0
smoke_choice: DW 0
'''


def main(output_name='FILER-SMOKE.d88', target_name='SMOKE-TARGET.d88'):
    source = (ROOT / 'src/filer.asm').read_text('ascii')
    # Diagnostic entries deliberately use an expanded image, independently
    # of the D000h production image, to keep CALL 4006h/4009h available.
    macro_start = source.index('SVC     MACRO')
    body_start = source.index('DIRBUF  EQU')
    # Keep diagnostic entries below the 8000h data window; the resident
    # filer code stays at D000h just as in the production image.
    source = (source[macro_start:body_start] +
              "        ORG 4000h\n        JP start\n        JP emergency_cleanup\n"
              "        JP test_smoke\n        JP test_emm\n        DB 0\n" + SMOKE +
              "        DS 0D000h-$\n" + source[body_start:])
    source = source.replace('        OFFSET  code_end', '        DS      code_end-$')
    path = ROOT / 'tmp/smoke.asm'
    path.write_text(source, encoding='ascii')
    subprocess.run([str(ROOT / '参考/z80as/z80as.exe'), '-l', '-o', 'tmp/SMOKE.bin',
                    'tmp/smoke.asm'], cwd=ROOT, check=True)
    disk = Disk()
    disk.add('SMOKE', (ROOT / 'tmp/SMOKE.bin').read_bytes(), load=0x4000, execute=0x4006)
    folder = disk.mkdir('TEST')
    disk.add('OBJECT', bytes(range(256)) * 21, directory=folder,
             load=0x9000, execute=0x9123)
    disk.add('日本語ソ', b'Japanese filename / Shift-JIS test\r\n', 3, folder)
    disk.add('BINARY', bytes(range(256)) * 5 + b'\x00\x1a\r\n', 3, folder)
    disk.add('RANDOM', bytes(range(256)) * 273 + bytes(128), 4, folder)
    child = disk.mkdir('CHILD', folder)
    disk.add('LOCKED', b'protected test\r\n', 3, child, protected=True)
    (ROOT / 'tmp' / output_name).write_bytes(d88(disk.finish(), 'FILER SMOKE'))
    (ROOT / 'tmp' / target_name).write_bytes(d88(Disk().finish(), 'SMOKE TARGET'))
    print('CALL 4006h: FD2:/TEST -> FD3:/TEST; CALL 4009h: FD2:/TEST -> EMM:/TEST')
    print('PEEK(400Ch): 3=copy returned, 80h=target exists, 81h=source missing')


if __name__ == '__main__':
    main()
