; BASIC-M25 error vector. IOCS errors do not necessarily return Carry:
; 00ACh dispatches through (059Eh), bypassing the active CALL stack.
io_install:
        ; ERRX restores 0570h's BASIC map before dispatching through
        ; 059Eh. CLEAR can give D000h-FFFFh different physical banks.
        ; Keep the hook visible after that restore, not just on entry
        ; to the IOCS call. Restore the original map together with 059Eh.
        LD      HL,0570h
        LD      DE,io_saved_basic_map
        LD      BC,8
        LDIR
        LD      HL,0580h
        LD      DE,0570h
        LD      BC,8
        LDIR
        LD      HL,(059Eh)
        LD      (io_saved_handler),HL
        LD      HL,io_error
        LD      (059Eh),HL
        LD      A,1
        LD      (io_installed),A
        LD      (io_sp),SP
        ; io_install itself has a return address on the stack.
        LD      HL,2
        ADD     HL,SP
        LD      (io_sp),HL
        LD      HL,io_operation_error
        LD      (io_resume),HL
        RET
io_uninstall:
        LD      A,(io_installed)
        OR      A
        RET     Z
        LD      HL,(io_saved_handler)
        LD      (059Eh),HL
        LD      HL,io_saved_basic_map
        LD      DE,0570h
        LD      BC,8
        LDIR
        XOR     A
        LD      (io_installed),A
        RET
io_error:
        OR      A
        JP      NZ,io_error_code
        LD      A,7Fh
io_error_code:
        LD      (io_code),A
        ; ERRX reaches here after restoring the temporary 0570h map.
        ; A direct driver error can still leave IOCS banks at 2000h-7FFFh.
        ; Restore those pages, then discard the interrupted CALL frames.
        DI
        LD      SP,(io_sp)
        LD      A,1
        OUT     (0B4h),A
        LD      HL,0581h
        LD      B,3
io_restore_map:
        LD      A,(HL)
        OUT     (0B5h),A
        INC     HL
        DJNZ    io_restore_map
        EI
        CALL    work_buffer_map
        CALL    copy_buffer_leave
        CALL    full_window
        LD      HL,(io_resume)
        JP      (HL)
io_operation_error:
        CALL    io_close_pending
        LD      A,(screen_owned)
        OR      A
        JP      Z,quit
        LD      A,(io_code)
        LD      HL,io_error_digits
        CALL    io_hex
        LD      DE,io_error_message
        CALL    show_status
        LD      A,1
        CALL    read_operation_key
        ; No write replay: abort the current batch and refresh both panes.
        JP      operation_finish
io_pending_error:
        LD      DE,io_pending_message
        CALL    show_status
        LD      A,1
        CALL    read_operation_key
        JP      operation_finish
io_close_pending:
        ; Keep the first error. A second error during CLOSE abandons that
        ; attempt and proceeds to the other unit, never re-entering it.
        LD      HL,(io_sp)
        PUSH    HL
        LD      HL,(io_resume)
        PUSH    HL
        LD      A,(io_code)
        PUSH    AF
        LD      (io_sp),SP
        LD      HL,io_close_source
        LD      (io_resume),HL
        LD      A,(target_open)
        OR      A
        JP      Z,io_close_source
        LD      A,81h
        SVC     2Eh
        JP      C,io_target_closed
        LD      HL,dst_path
        CALL    select_path
        LD      A,81h
        LD      B,0FFh
        SVC     38h
io_target_closed:
        XOR     A
        LD      (target_open),A
io_close_source:
        LD      HL,io_close_done
        LD      (io_resume),HL
        LD      A,(source_open)
        OR      A
        JP      Z,io_close_done
        LD      A,80h
        SVC     2Eh
        JP      C,io_source_closed
        LD      HL,src_path
        CALL    select_path
        LD      A,80h
        LD      B,0FFh
        SVC     38h
io_source_closed:
        XOR     A
        LD      (source_open),A
io_close_done:
        POP     AF
        LD      (io_code),A
        POP     HL
        LD      (io_resume),HL
        POP     HL
        LD      (io_sp),HL
        RET
io_hex:
        PUSH    AF
        RRCA
        RRCA
        RRCA
        RRCA
        CALL    io_hex_digit
        POP     AF
io_hex_digit:
        AND     0Fh
        ADD     A,'0'
        CP      '9'+1
        JP      C,io_hex_store
        ADD     A,7
io_hex_store:
        LD      (HL),A
        INC     HL
        RET
io_saved_handler: DW 0
io_saved_basic_map: DS 8
io_installed: DB 0
io_sp: DW 0
io_resume: DW 0
io_code: DB 0
io_error_message: ; Shift-JIS message, generated from messages.json
        DB 049h,04Fh,043h,053h,083h,047h,083h,089h,081h,05Bh,020h
; end message: io_error_message
io_error_digits: ; Shift-JIS message, generated from messages.json
        DB 030h,030h,03Ah,020h,08Fh,088h,097h,09Dh,092h,086h,092h,066h,081h,042h,091h,095h
        DB 092h,075h,081h,045h,083h,070h,083h,058h,082h,0F0h,08Ah,06Dh,094h,046h,08Ch,0E3h
        DB 081h,041h,089h,0BDh,082h,0A9h,083h,04Ch,081h,05Bh,082h,0F0h,089h,09Fh,082h,0B5h
        DB 082h,0C4h,082h,0ADh,082h,0BEh,082h,0B3h,082h,0A2h,081h,042h,000h
; end message: io_error_digits
io_panel_message: ; Shift-JIS message, generated from messages.json
        DB 097h,098h,097h,070h,095h,073h,089h,0C2h,03Ah,020h,049h,04Fh,043h,053h,020h
; end message: io_panel_message
io_panel_digits: ; Shift-JIS message, generated from messages.json
        DB 030h,030h,000h
; end message: io_panel_digits
io_panel_help: ; Shift-JIS message, generated from messages.json
        DB 083h,066h,083h,042h,083h,058h,083h,04Eh,081h,045h,091h,095h,092h,075h,081h,045h
        DB 083h,070h,083h,058h,082h,0F0h,08Ah,06Dh,094h,046h,000h
; end message: io_panel_help
io_unknown_free: ; Shift-JIS message, generated from messages.json
        DB 08Bh,0F3h,082h,0ABh,097h,065h,097h,0CAh,095h,073h,096h,0BEh,000h
; end message: io_unknown_free
io_pending_message: ; Shift-JIS message, generated from messages.json
        DB 091h,04Fh,082h,0CCh,08Fh,049h,097h,0B9h,08Fh,088h,097h,09Dh,082h,0C9h,08Eh,0B8h
        DB 094h,073h,081h,042h,083h,066h,083h,042h,083h,058h,083h,04Eh,082h,0F0h,096h,0DFh
        DB 082h,0B5h,082h,0C4h,08Dh,0C4h,08Eh,08Eh,08Dh,073h,081h,042h,089h,0BDh,082h,0A9h
        DB 083h,04Ch,081h,05Bh,082h,0C5h,096h,0DFh,082h,0E9h,000h
; end message: io_pending_message
