; ARGO adapter. SYSLOADER packs the first ARGO immediately below its
; manager. Our complete resident image must remain above the MM4/MM5
; scratch windows. The installer places this ARGO in slot 1.
argo_invoke:
        PUSH AF
        PUSH BC
        PUSH DE
        PUSH HL
        PUSH IX
        PUSH IY
        LD HL,argo_image_start
        LD DE,0C000h
        OR A
        SBC HL,DE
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
        LD A,4
        OUT (0B4h),A
        LD A,(0584h)
        LD (argo_window4),A
        LD A,(argo_context_block)
        OUT (0B5h),A
        LD (0584h),A
        EI
        ; Includes MLMD, device/parser work, line input and DIRBUF.
        LD HL,0800h
        LD DE,08000h
        LD BC,01000h
        LDIR
        ; Device definitions/current-directory state live in RAM block 1.
        ; Use the other half of the same context block; no extra block.
        LD HL,02000h
        LD DE,09000h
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
        LD HL,08000h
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
        LD A,4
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
argo_context_block: DB 0
argo_window4: DB 0
argo_call_map: DS 8
