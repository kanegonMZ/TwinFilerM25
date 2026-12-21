; Adapted from user-supplied another/SYS.ASM: reserve one free physical
; block and copy all 8 KiB of text VRAM (38h), including attributes/kanji.
; No IOCS or stack access while the common 0000h window is switched.
screen_capture:
        LD      A,(05EDh)
        AND     1
        JR      Z,capture_scan
        LD      A,(05E8h)
        CP      79
        JR      Z,capture_scan
        SCF
        RET
capture_scan:
        CALL    allocate_block
        JR      NC,capture_found
        SVC     20h
        SCF
        RET
capture_found:
        PUSH    AF
        XOR     A
        CALL    graphics_capture
        POP     AF
        LD      (screen_block),A
        LD      A,1
        LD      (screen_saved),A
        LD      HL,05E2h
        LD      DE,screen_work
        LD      BC,20
        LDIR
        LD      A,(060Dh)
        LD      (screen_klist),A
        ; CURSW is outside the 05E2h-05F5h screen-work snapshot.
        ; TMOD C=2 uses 0=off, 1=on, 2=on during keyboard input.
        LD      A,(05D3h)
        LD      (screen_cursor_mode),A
        LD      A,(05EDh)
        AND     1
        LD      (screen_smooth),A
        LD      A,(screen_block)
        LD      C,A
        LD      B,38h
        CALL    screen_block_copy
        OR      A
        RET
screen_restore:
        LD      A,(screen_saved)
        OR      A
        RET     Z
        CALL    graphics_exit
        ; Restore geometry before pixels: TWID/KLIST may clear the text.
        LD      A,(screen_work+11)
        LD      (05EDh),A
        LD      A,(screen_work+6)
        CP      79
        LD      B,0
        JR      Z,restore_height
        INC     B
restore_height:
        LD      A,(screen_smooth)
        LD      C,A
        LD      A,(screen_work+7)
        ADD     A,C
        CP      19
        JR      NZ,restore_12
        SET     1,B
restore_12:
        CP      11
        JR      NZ,restore_width
        SET     2,B
restore_width:
        LD      A,B
        SVC     6Ch
restore_modes:
        LD      C,1
        LD      A,(screen_klist)
        SVC     66h
        LD      A,(screen_block)
        LD      B,A
        LD      C,38h
        CALL    screen_block_copy
        LD      HL,screen_work
        LD      DE,05E2h
        LD      BC,20
        LDIR
        LD      HL,(05E4h)
        LD      A,(05E6h)
        SUB     L
        INC     A
        LD      E,A
        LD      A,(05E7h)
        SUB     H
        INC     A
        LD      D,A
        SVC     6Dh
        LD      HL,(screen_work)
        SVC     6Fh
        ; TWARE/CMOV can alter work flags. Restore the exact saved bytes.
        LD      HL,screen_work
        LD      DE,05E2h
        LD      BC,20
        LDIR
        CALL    screen_scroll_restore
        ; Restore through IOCS, not just CURSW: it also reinitializes
        ; the cursor's timer/blink state at the restored position.
        LD      C,2
        LD      A,(screen_cursor_mode)
        SVC     66h
        LD      A,(screen_block)
        CALL    release_block
        XOR     A
        LD      (screen_saved),A
        LD      (screen_owned),A
        RET
; DSPSA (05EFh) is the character-address origin, and 05F3h is
; the fractional vertical scroll count used by IOCS's interrupt handler.
; Restoring RAM alone leaves the write-only CRTC at the filer's origin.
screen_scroll_restore:
        LD      HL,(screen_work+13)
        DI
        LD      A,1
        OUT     (0F4h),A
        LD      A,L
        OUT     (0F5h),A
        LD      A,2
        OUT     (0F4h),A
        LD      A,H
        OUT     (0F5h),A
        LD      A,9
        OUT     (0F4h),A
        LD      A,(screen_work+17)
        OUT     (0F5h),A
        EI
        RET
screen_block_copy:
        PUSH    AF
        PUSH    BC
        PUSH    DE
        PUSH    HL
        LD      (screen_blocks),BC
        LD      HL,0
        DI
screen_copy_chunk:
        LD      (screen_offset),HL
        XOR     A
        OUT     (0B4h),A
        LD      A,(screen_blocks+1)
        OUT     (0B5h),A
        LD      DE,input
        LD      BC,256
        LDIR
        XOR     A
        OUT     (0B4h),A
        LD      A,(screen_blocks)
        OUT     (0B5h),A
        LD      HL,input
        LD      DE,(screen_offset)
        LD      BC,256
        LDIR
        EX      DE,HL
        LD      A,H
        CP      20h
        JR      C,screen_copy_chunk
        XOR     A
        OUT     (0B4h),A
        OUT     (0B5h),A
        EI
        POP     HL
        POP     DE
        POP     BC
        POP     AF
        RET
screen_saved: DB 0
screen_block: DB 0
screen_klist: DB 0
screen_cursor_mode: DB 0
screen_smooth: DB 0
screen_blocks: DW 0
screen_offset: DW 0
screen_work: DS 20

; The same allocator is used for the screen snapshot and copy buffer.
allocate_block:
        LD      HL,0540h
        LD      B,30h
        LD      C,0
allocate_scan:
        LD      A,(HL)
        CP      40h
        JR      Z,allocate_found
        INC     HL
        INC     C
        DJNZ    allocate_scan
        SCF
        RET
allocate_found:
        LD      (HL),0C0h
        LD      A,C
        OR      A
        RET
release_block:
        LD      E,A
        LD      D,0
        LD      HL,0540h
        ADD     HL,DE
        LD      (HL),40h
        RET

; Map the copy block into DATA and update its IOCS transfer-map entry.
copy_buffer_enter:
        CALL    copy_buffer_reserve
        JP      copy_buffer_map
copy_buffer_reserve:
        LD      A,(copy_buffer_owned)
        OR      A
        RET     NZ
        CALL    allocate_block
        JP      C,error_memory
        LD      (copy_buffer_block),A
        LD      A,1
        LD      (copy_buffer_owned),A
        RET
copy_buffer_map:
        PUSH    AF
        LD      A,(0578h+DATA/8192)
        LD      (copy_buffer_transfer),A
        LD      A,DATA/8192
        OUT     (0B4h),A
        IN      A,(0B5h)
        LD      (copy_buffer_window),A
        LD      A,DATA/8192
        OUT     (0B4h),A
        LD      A,(copy_buffer_block)
        OUT     (0B5h),A
        LD      (0578h+DATA/8192),A
        LD      A,1
        LD      (copy_buffer_mapped),A
        POP     AF
        RET
copy_buffer_leave:
        LD      A,(copy_buffer_mapped)
        OR      A
        RET     Z
        XOR     A
        LD      (copy_buffer_mapped),A
        LD      A,DATA/8192
        OUT     (0B4h),A
        LD      A,(copy_buffer_window)
        OUT     (0B5h),A
        LD      A,(copy_buffer_transfer)
        LD      (0578h+DATA/8192),A
        RET
copy_buffer_release:
        CALL    copy_buffer_leave
        LD      A,(copy_buffer_owned)
        OR      A
        RET     Z
        XOR     A
        LD      (copy_buffer_owned),A
        LD      A,(copy_buffer_block)
        JP      release_block
copy_buffer_owned: DB 0
copy_buffer_block: DB 0
copy_buffer_mapped: DB 0
copy_buffer_window: DB 0
copy_buffer_transfer: DB 0

; One lifetime-owned block holds all lists, paths and scratch buffers.
; Keep CALL, BASIC-error and sector-transfer maps coherent with WORKBASE.
work_buffer_acquire:
        CALL    allocate_block
        JR      NC,work_buffer_found
        SVC     20h
        SCF
        RET
work_buffer_found:
        LD      (work_buffer_block),A
        LD      A,(0580h+WORKBASE/8192)
        LD      (work_buffer_call),A
        LD      A,WORKBASE/8192
        OUT     (0B4h),A
        IN      A,(0B5h)
        LD      (work_buffer_window),A
        LD      A,1
        LD      (work_buffer_owned),A
        CALL    work_buffer_map
        LD      HL,WORKBASE
        LD      (HL),0
        LD      DE,WORKBASE+1
        LD      BC,8191
        LDIR
        OR      A
        RET
work_buffer_map:
        LD      A,(work_buffer_owned)
        OR      A
        RET     Z
        LD      A,WORKBASE/8192
        OUT     (0B4h),A
        LD      A,(work_buffer_block)
        OUT     (0B5h),A
        LD      (0580h+WORKBASE/8192),A
        LD      (0570h+WORKBASE/8192),A
        LD      (0578h+WORKBASE/8192),A
        RET
work_buffer_release:
        LD      A,(work_buffer_owned)
        OR      A
        RET     Z
        XOR     A
        LD      (work_buffer_owned),A
        LD      A,WORKBASE/8192
        OUT     (0B4h),A
        LD      A,(work_buffer_window)
        OUT     (0B5h),A
        LD      A,(work_buffer_call)
        LD      (0580h+WORKBASE/8192),A
        ; io_uninstall and saved_map restore the IOCS maps immediately.
        LD      A,(work_buffer_block)
        JP      release_block
work_buffer_owned: DB 0
work_buffer_block: DB 0
work_buffer_window: DB 0
work_buffer_call: DB 0
