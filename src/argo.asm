; Keep the resident body in place. One unused upper page is shared
; by the workspace, caller context and copy buffer.
argo_invoke:
        PUSH AF
        PUSH BC
        PUSH DE
        PUSH HL
        PUSH IX
        PUSH IY
        CALL argo_select_window
        JP C,argo_unavailable
        CALL allocate_block
        JP C,argo_unavailable
        LD (argo_context_block),A
        LD HL,0580h
        LD DE,argo_call_map
        LD BC,8
        LDIR
        ; Capture the actual ARGO mapping, rather than BASIC's CALL map.
        DI
        XOR A
        OUT (0B4h),A
        LD HL,0580h
        LD B,8
argo_read_map:
        IN A,(0B5h)
        LD (HL),A
        INC HL
        DJNZ argo_read_map
        LD A,DATA/8192
        OUT (0B4h),A
        LD A,(0580h+DATA/8192)
        LD (argo_window4),A
        LD A,(argo_context_block)
        OUT (0B5h),A
        LD (0580h+DATA/8192),A
        EI
        ; Includes MLMD, device/parser work, line input and DIRBUF.
        LD HL,0800h
        LD DE,DATA
        LD BC,01000h
        LDIR
        ; Device definitions/current-directory state live in RAM block 1.
        ; Use the other half of the same context block; no extra block.
        LD HL,02000h
        LD DE,DATA+1000h
        LD BC,01000h
        LDIR
        ; Do not borrow a logical unit that the suspended caller owns.
        LD A,80h
        SVC 2Eh
        JR NC,argo_busy
        LD A,81h
        SVC 2Eh
        JR NC,argo_busy
        LD A,1
        LD (argo_mode),A
        CALL load_entry
        XOR A
        LD (argo_mode),A
        JR argo_restore
argo_busy:
        SVC 20h
argo_restore:
        LD A,(exit_commit)
        OR A
        CALL Z,restore_device_state
        ; Work-buffer release has restored the context mapping even
        ; when SHIFT+Q already committed the caller's device state.
        LD HL,DATA
        LD DE,0800h
        LD BC,01000h
        LDIR
        LD A,(exit_commit)
        OR A
        JR Z,argo_restore_map
        XOR A
        LD (exit_commit),A
        LD A,(exit_drive)
        LD (0842h),A
argo_restore_map:
        DI
        LD A,DATA/8192
        OUT (0B4h),A
        LD A,(argo_window4)
        OUT (0B5h),A
        LD HL,argo_call_map
        LD DE,0580h
        LD BC,8
        LDIR
        EI
        LD A,(argo_context_block)
        CALL release_block
        CALL print_exit_name
        JR argo_return
argo_unavailable:
        SVC 20h
argo_return:
        POP IY
        POP IX
        POP HL
        POP DE
        POP BC
        POP AF
        RET
argo_select_window:
        LD A,(argo_windows_ready)
        OR A
        RET NZ
        LD HL,argo_image_start
        LD A,H
        RLCA
        RLCA
        RLCA
        AND 7
        LD B,A
        LD HL,(data_end)
        LD DE,argo_image_start
        ADD HL,DE
        LD A,H
        RLCA
        RLCA
        RLCA
        AND 7
        LD C,A
        LD E,5
        CP E
        JR C,argo_window_found
        LD A,E
        CP B
        JR C,argo_window_found
        LD E,4
argo_window_scan:
        LD A,E
        CP B
        JR C,argo_window_found
        CP C
        JR Z,argo_window_next
        JR NC,argo_window_found
argo_window_next:
        INC E
        LD A,E
        CP 8
        JR C,argo_window_scan
        SCF
        RET
argo_window_found:
        LD A,E
        SUB 5
        LD (argo_work_delta),A
        LD HL,data_end+2
argo_patch_next:
        LD E,(HL)
        INC HL
        LD D,(HL)
        INC HL
        LD A,D
        AND E
        INC A
        JR Z,argo_patch_done
        PUSH HL
        LD A,(argo_work_delta)
        BIT 6,D
        JR NZ,argo_patch_byte
        ADD A,A
        ADD A,A
        ADD A,A
        ADD A,A
        ADD A,A
argo_patch_byte:
        RES 6,D
        LD HL,argo_image_start
        ADD HL,DE
        ADD A,(HL)
        LD (HL),A
        POP HL
        JR argo_patch_next
argo_patch_done:
        LD A,1
        LD (argo_windows_ready),A
        OR A
        RET
argo_windows_ready: DB 0
argo_work_delta: DB 0
argo_window4: DB 0
argo_call_map: DS 8
