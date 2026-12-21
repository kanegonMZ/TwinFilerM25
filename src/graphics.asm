; SCREN's masks are interpreted differently by each graphics mode.
; Suppress the hardware viewport instead, without changing VRAM or
; IOCS's saved viewport. HVIEW re-applies it when graphics are shown.
command_graphics:
        LD      A,(graphics_hidden)
        XOR     1
        LD      (graphics_hidden),A
        CALL    graphics_output
        JP      event_loop
graphics_output:
        OR      A
        JR      Z,graphics_restore
        LD      A,8Ch            ; Auto-increment from horizontal start.
        DI
        OUT     (0BCh),A
        XOR     A
        OUT     (0BDh),A
        OUT     (0BDh),A         ; Identical boundaries give zero width.
        EI
        RET
graphics_restore:
        LD      HL,0D61h
        OR      A
        SVC     56h
        RET
graphics_exit:
        LD      A,(graphics_hidden)
        OR      A
        RET     Z
        JR      graphics_restore
graphics_capture:
        XOR     A
        LD      (graphics_hidden),A
        RET

; Read only the first data sector through the BRD index. This works even
; for a one-record file, without opening a logical unit or rounding EOF.
command_info:
        CALL    selected_entry
        JP      Z,event_loop
        LD      DE,msg_file_info
        LD      A,(item)
        CP      4
        JR      NZ,info_status
        LD      HL,(item+20)
        LD      A,H
        OR      L
        JR      Z,info_brd
        CALL    get_panel
        CALL    select_path
        LD      BC,(item+30)
        CALL    info_read_sector
        LD      BC,(SECTOR)
        LD      A,B
        OR      C
        JP      Z,error_changed
        CALL    info_read_sector
        LD      HL,item+18
        BIT     1,(HL)
        JR      NZ,info_compressed
        LD      HL,SECTOR
        LD      DE,gload_signature
        LD      B,16
info_signature_loop:
        LD      A,(DE)
        CP      (HL)
        JR      NZ,info_brd
        INC     HL
        INC     DE
        DJNZ    info_signature_loop
        LD      DE,image_x
        LD      BC,8
        LDIR
        LD      A,(HL)
        LD      HL,msg_gload
        JR      info_finish_header
info_read_sector:
        LD      HL,SECTOR
        LD      DE,256
        JP      raw_read
info_brd:
        LD      DE,msg_brd
info_status:
        CALL    show_transient_status
        JP      event_loop
info_compressed:
        LD      HL,SECTOR
        LD      A,(HL)
        LD      (image_mode),A
        INC     HL
        BIT     5,A
        JR      NZ,info_color_block
        BIT     3,A
        JR      Z,info_coords
        LD      DE,24
        ADD     HL,DE
        JR      info_coords
info_color_block:
        INC     HL
info_coords:
        AND     7
        JR      Z,info_full_size
        LD      DE,image_x
        CALL    unpack_image_pair
        CALL    unpack_image_pair
        JR      info_compressed_ready
info_full_size:
        ; Version 3.1D stored the mode only and used the full screen.
        LD      HL,0
        LD      (image_x),HL
        LD      (image_y),HL
        CALL    image_mode_width
        LD      (image_width),HL
        CALL    image_mode_height
        LD      (image_height),HL
info_compressed_ready:
        LD      A,(image_mode)
        LD      HL,msg_compressed
info_finish_header:
        LD      (image_mode),A
        EX      DE,HL
        CALL    show_transient_status
        LD      DE,line_buffer
        LD      HL,image_width
        CALL    info_emit_word
        LD      A,'x'
        CALL    emit_char
        LD      HL,image_height
        CALL    info_emit_word
        LD      HL,info_xy
        CALL    info_emit_text
        LD      HL,image_x
        CALL    info_emit_word
        LD      A,','
        CALL    emit_char
        LD      HL,image_y
        CALL    info_emit_word
        LD      HL,info_colors
        CALL    info_emit_text
        CALL    image_mode_colors
        CALL    info_emit_number
        LD      HL,info_mode
        CALL    info_emit_text
        CALL    image_mode_width
        CALL    info_emit_number
        LD      A,'x'
        CALL    emit_char
        CALL    image_mode_height
        CALL    info_emit_number
        XOR     A
        CALL    emit_char
        LD      HL,1700h
        CALL    position
        LD      DE,line_buffer
        CALL    puts
        JP      event_loop
image_mode_width:
        LD      HL,320
        LD      A,(image_mode)
        BIT     7,A
        JR      image_mode_extent
image_mode_height:
        LD      HL,200
        LD      A,(image_mode)
        BIT     6,A
image_mode_extent:
        RET     Z
        ADD     HL,HL
        RET
image_mode_colors:
        LD      A,(image_mode)
        AND     30h
        LD      HL,4
        RET     Z
        LD      HL,16
        CP      10h
        RET     Z
        LD      HL,256
        RET
info_emit_word:
        LD      A,(HL)
        INC     HL
        LD      H,(HL)
        LD      L,A
info_emit_number:
        PUSH    DE
        LD      D,0
        CALL    decimal24
        POP     DE
        LD      HL,number_buffer
info_skip_spaces:
        LD      A,(HL)
        CP      ' '
        JR      NZ,info_emit_text
        INC     HL
        JR      info_skip_spaces
info_emit_text:
        CALL    str_copy
        DEC     DE
        RET
unpack_image_pair:
        ; X = (byte0 & 127)*8 + (byte1 >> 5). Y = (byte1 & 1)*256+byte2.
        LD      A,(HL)
        AND     7Fh
        INC     HL
        LD      C,(HL)
        INC     HL
        PUSH    HL
        LD      L,A
        LD      H,0
        ADD     HL,HL
        ADD     HL,HL
        ADD     HL,HL
        LD      A,C
        RLCA
        RLCA
        RLCA
        AND     7
        OR      L
        LD      (DE),A
        INC     DE
        LD      A,H
        LD      (DE),A
        INC     DE
        POP     HL
        LD      A,(HL)
        INC     HL
        LD      (DE),A
        INC     DE
        LD      A,C
        AND     1
        LD      (DE),A
        INC     DE
        RET

; Invoke the graphics extension used by BASIC's TRON verb. Its machine
; entry takes the expanded string in DE/B, NZ for load, and the saved
; MM3 bank in C. Check the interpreter's actual TRON hook before mapping
; bank 7. Calling its load entry leaves the suspended BASIC parser alone.
command_tron:
        LD      HL,item_name
        CALL    validate_name_at
        JP      C,error_input
        CALL    get_panel
        LD      DE,src_file
        CALL    str_copy
        DEC     DE
        LD      HL,item_name
        CALL    str_copy
        LD      A,(source_open)
        LD      HL,target_open
        OR      (HL)
        JP      NZ,io_pending_error
        LD      A,81h           ; The TRON extension itself uses LU81.
        SVC     2Eh
        JP      NC,io_pending_error
        DI
        LD      A,2
        OUT     (0B4h),A
        LD      A,(basic_tron_map)
        OUT     (0B5h),A
        LD      HL,(0513Dh)     ; BASIC-M25 V2.0B jump table, token A9.
        LD      DE,05833h
        OR      A
        SBC     HL,DE
        JP      NZ,tron_no_extension
        LD      HL,05833h
        LD      DE,tron_hook
        LD      B,30
tron_check:
        LD      A,(DE)
        CP      (HL)
        JP      NZ,tron_no_extension
        INC     HL
        INC     DE
        DJNZ    tron_check
        CALL    tron_restore_mm2
        CALL    get_panel
        LD      DE,dst_path
        CALL    str_copy
        LD      A,(graphics_hidden)
        OR      A
        CALL    NZ,graphics_restore
        CALL    graphics_capture
        LD      HL,tron_failed
        LD      (io_resume),HL
        LD      (io_sp),SP
        LD      A,(05F8h)
        AND     2
        LD      (preview_background),A
        CALL    tron_hide_text
        ; GINIT may restore the viewport while reading a different mode.
        ; Clear the filer's text behind the closed viewport before loading.
        XOR     A
        SVC     70h
        ; TRON maps all of MM4-MM7 for graphics. Run its return stub
        ; from common RAM, above the active stack frames.
        LD      HL,-(tron_stub_end-tron_stub)
        ADD     HL,SP
        LD      SP,HL
        PUSH    HL
        EX      DE,HL
        LD      HL,tron_stub
        LD      BC,tron_stub_end-tron_stub
        LDIR
        LD      HL,src_file
        CALL    str_len
        LD      DE,src_file
        LD      HL,tron_loaded
        EX      (SP),HL
        JP      (HL)
tron_loaded:
        LD      SP,(io_sp)
        CALL    graphics_capture
tron_preview:
        CALL    tron_hide_text
        LD      A,1
        SVC     0Dh
        PUSH    BC
        LD      HL,(05E8h)
        LD      DE,184Fh
        OR      A
        SBC     HL,DE
        JR      NZ,tron_preview_reset
        LD      A,(0CEDh)
        AND     20h
        JR      Z,tron_preview_show_text
tron_preview_reset:
        CALL    tron_reset_modes
tron_preview_show_text:
        CALL    tron_show_text
        POP     BC
        BIT     7,C
        JP      Z,event_loop
        LD      A,B
        CP      KEYARGO
        JP      Z,special_argo
        JP      event_loop
tron_failed:
        LD      A,1
        LD      (target_open),A ; CLOSE checks whether TRON got as far as OPEN.
        LD      HL,io_operation_error
        LD      (io_resume),HL
        CALL    tron_restore_text
        CALL    tron_show_text
        CALL    update_screen
        JP      io_operation_error
tron_hide_text:
        LD      C,4
        XOR     A
        SVC     66h
        LD      HL,0
        LD      DE,0C800h
        SVC     6Eh
        RET
tron_show_text:
        LD      HL,0
        LD      DE,0C850h
        SVC     6Eh
        LD      C,4
        LD      A,(preview_background)
        SVC     66h
        LD      A,1
        LD      (screen_dirty),A
        RET
tron_restore_text:
        LD      HL,(05E8h)
        LD      DE,184Fh
        OR      A
        SBC     HL,DE
        RET     Z
tron_reset_modes:
        ; 320 x 200, 16 colors, and the filer's full 80 x 25 text window.
        LD      A,10h
        SVC     51h
        JP      screen_init
tron_no_extension:
        CALL    tron_restore_mm2
        LD      DE,msg_tron_missing
        CALL    show_status
        LD      A,1
        CALL    read_operation_key
        JP      event_loop
tron_restore_mm2:
        LD      A,2
        OUT     (0B4h),A
        LD      A,(0582h)
        OUT     (0B5h),A
        EI
        RET
tron_stub:
        LD      A,3
        DI
        OUT     (0B4h),A
        IN      A,(0B5h)
        LD      C,A
        LD      A,3
        OUT     (0B4h),A
        LD      A,7
        OUT     (0B5h),A
        XOR     A
        INC     A               ; NZ selects TRON rather than TROFF.
        CALL    07000h
        OUT     (0B5h),A
        EI
        RET
tron_stub_end:
tron_hook:
        DB 0F6h,0AFh,0F5h,0CDh,0C8h,081h,0F3h,03Eh,03h,0D3h
        DB 0B4h,0DBh,0B5h,04Fh,03Eh,03h,0D3h,0B4h,03Eh,07h
        DB 0D3h,0B5h,0F1h,0CDh,00h,070h,0D3h,0B5h,0FBh,0C9h
gload_signature: DB "graphic data 000"
msg_file_info: ; Shift-JIS message, generated from messages.json
        DB 083h,074h,083h,040h,083h,043h,083h,08Bh,08Fh,0EEh,095h,0F1h,082h,0CDh,08Fh,0E3h
        DB 092h,069h,082h,0C9h,095h,05Ch,08Eh,0A6h,000h
; end message: msg_file_info
msg_brd: ; Shift-JIS message, generated from messages.json
        DB 042h,052h,044h,08Ch,060h,08Eh,0AEh,081h,042h,089h,0E6h,091h,09Ch,083h,077h,083h
        DB 062h,083h,05Fh,082h,0C8h,082h,0B5h,000h
; end message: msg_brd
msg_gload: ; Shift-JIS message, generated from messages.json
        DB 047h,04Ch,04Fh,041h,044h,089h,0E6h,091h,09Ch,000h
; end message: msg_gload
msg_compressed: ; Shift-JIS message, generated from messages.json
        DB 088h,0B3h,08Fh,06Bh,089h,0E6h,091h,09Ch,000h
; end message: msg_compressed
msg_tron_missing: ; Shift-JIS message, generated from messages.json
        DB 054h,052h,04Fh,04Eh,089h,0E6h,091h,09Ch,08Ah,067h,092h,0A3h,082h,0AAh,08Ch,0A9h
        DB 082h,0C2h,082h,0A9h,082h,0E8h,082h,0DCh,082h,0B9h,082h,0F1h,000h
; end message: msg_tron_missing
info_xy: DB "  X,Y=",0
info_mode: ; Shift-JIS message, generated from messages.json
        DB 020h,020h,089h,0E6h,096h,0CAh,03Dh,000h
; end message: info_mode
info_colors: ; Shift-JIS message, generated from messages.json
        DB 020h,020h,090h,046h,090h,094h,03Dh,000h
; end message: info_colors
image_x: DW 0
image_y: DW 0
image_width: DW 0
image_height: DW 0
image_mode: DB 0
graphics_hidden: DB 0
preview_background: DB 0
basic_tron_map: DB 0
