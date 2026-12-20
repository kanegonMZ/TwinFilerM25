screen_init:
        ; Request kanji first: CRT extensions can enable smooth scroll
        ; as a side effect. Then explicitly use software scroll and 25 rows.
        LD      C,0
        LD      A,1
        SVC     66h
        LD      HL,05EDh
        RES     0,(HL)
        XOR     A
        SVC     6Ch
        LD      C,1
        XOR     A
        SVC     66h
screen_window:
        LD      HL,0
        LD      DE,1950h
        SVC     6Dh
        LD      C,2
        XOR     A
        SVC     66h
        LD      C,3
        LD      A,1
        SVC     66h
        LD      HL,05EDh
        RES     0,(HL)
        CALL    screen_patch_layout
        LD      A,1
        LD      (screen_owned),A
        LD      (screen_dirty),A
        RET
position:
        PUSH    AF
        PUSH    BC
        PUSH    DE
        PUSH    HL
        SVC     6Fh
        POP     HL
        POP     DE
        POP     BC
        POP     AF
        RET
puts:
        PUSH    AF
        PUSH    BC
        PUSH    DE
        PUSH    HL
        LD      A,(text_color)
        LD      (05F4h),A
        SVC     65h
        POP     HL
        POP     DE
        POP     BC
        POP     AF
        RET
blank_line:
        LD      HL,line_buffer
        LD      B,80
blank_line_loop:
        LD      (HL),' '
        INC     HL
        DJNZ    blank_line_loop
        LD      (HL),0
        RET
clear_status:
        XOR     A
        LD      (help_visible),A
        LD      (status_transient),A
message_position:
        LD      HL,1700h
        LD      DE,0250h
        LD      A,82h           ; TCLR: erase only the two message rows.
        SVC     70h
status_reposition:
status_position:
        LD      HL,1800h
        JP      position
command_help:
        CALL    draw_help
        JP      event_loop
draw_help:
        CALL    clear_status
        LD      A,1
        LD      (help_visible),A
help_first_position:
        LD      HL,1700h
        CALL    position
        LD      DE,key_help1
        CALL    puts
help_second_position:
        LD      HL,1800h
        CALL    position
        LD      DE,key_help2
        JP      puts
show_transient_status:
        CALL    show_status
        LD      A,1
        LD      (status_transient),A
        RET
show_status:
        PUSH    DE
        CALL    clear_status
        LD      A,2             ; Clear when returning to the main key loop.
        LD      (status_transient),A
        POP     HL
        LD      DE,line_buffer
        LD      B,78
        CALL    fit_text
        LD      A,6
        LD      (text_color),A
        LD      DE,line_buffer
        JP      puts
input_line:
        LD      HL,empty
input_line_default:
        LD      (input_default),HL
        PUSH    DE
        CALL    input_window
        CALL    clear_status
input_prompt_position:
        LD      HL,1700h
        CALL    position
        LD      A,05h
        SVC     03h             ; CTRL-E: clear the old logical line tail
        POP     DE
        CALL    puts            ; prompt above the input line
input_field_position:
        LD      HL,1800h
        CALL    position
        LD      A,05h
        SVC     03h             ; terminate/clear the actual GETL line
        LD      DE,(input_default)
        CALL    puts
input_default_position:
        LD      HL,1800h
        CALL    position
        LD      C,2
        LD      A,1
        SVC     66h
        SVC     0Ch
        PUSH    AF
        PUSH    DE
        LD      C,2
        XOR     A
        SVC     66h
        CALL    full_window
        CALL    clear_status
        POP     HL
        POP     AF
        RET     C
        LD      DE,input
        LD      B,255
input_line_copy:
        LD      A,(HL)
        OR      A
        JP      Z,input_line_done
        CP      0Dh
        JP      Z,input_line_done
        LD      (DE),A
        INC     HL
        INC     DE
        DJNZ    input_line_copy
        SCF
        RET
input_line_done:
        XOR     A
        LD      (DE),A
        RET
; Restrict GETL scrolling to the two reserved rows, including long
; path input and its default text. Restore the full drawing window after.
input_window:
        ; Smooth scrolling (SCROLL bit0) only supports an origin of 0.
        ; Use software scrolling while GETL owns the bottom two rows.
        LD      A,(05EDh)
        LD      (input_scroll),A
        AND     0FEh
        LD      (05EDh),A
        LD      A,1
        LD      (input_active),A
        LD      A,(status_position+2)
        DEC     A
        LD      H,A
        LD      L,0
        LD      DE,0250h
        SVC     6Dh
        RET
full_window:
        LD      A,(input_active)
        OR      A
        RET     Z
        LD      A,(05E9h)
        INC     A
        LD      D,A
        LD      E,80
        LD      HL,0
        SVC     6Dh
        LD      A,(input_scroll)
        LD      (05EDh),A
        XOR     A
        LD      (input_active),A
        RET
input_scroll: DB 0
input_active: DB 0
fit_text:
        ; HL NUL/CR text -> DE, B max bytes/columns. A Shift-JIS
        ; character must fit completely; never split its trail byte.
fit_text_loop:
        LD      A,B
        OR      A
        JP      Z,fit_text_end
        LD      A,(HL)
        OR      A
        JP      Z,fit_text_end
        CP      0Dh
        JP      Z,fit_text_end
        CP      81h
        JP      C,fit_text_one
        CP      0A0h
        JP      C,fit_text_two
        CP      0E0h
        JP      C,fit_text_one
fit_text_two:
        LD      A,B
        CP      2
        JP      C,fit_text_end
        LD      A,(HL)
        LD      (DE),A
        INC     HL
        INC     DE
        DEC     B
fit_text_one:
        LD      A,(HL)
        LD      (DE),A
        INC     HL
        INC     DE
        DEC     B
        JP      fit_text_loop
fit_text_end:
        XOR     A
        LD      (DE),A
        RET
refresh_both:
        LD      HL,panel_left
        LD      DE,LEFTDIR
        CALL    refresh_one
        LD      HL,panel_right
        LD      DE,RIGHTDIR
        JP      refresh_one
refresh_active:
        CALL    get_panel
refresh_one:
        LD      (refresh_panel),HL
        LD      (refresh_dir),DE
        LD      BC,panel_left
        OR      A
        SBC     HL,BC
        LD      HL,cached_left+1
        JR      Z,refresh_invalidate
        LD      HL,cached_right+1
refresh_invalidate:
        LD      (HL),0FFh       ; No valid top row has this index.
        LD      HL,(io_sp)
        LD      (refresh_saved_sp),HL
        LD      HL,(io_resume)
        LD      (refresh_saved_resume),HL
        LD      (io_sp),SP
        LD      HL,refresh_failed
        LD      (io_resume),HL
        LD      HL,(refresh_panel)
        CALL    read_directory
        XOR     A
        LD      (scan_index),A
        LD      (refresh_count),A
refresh_loop:
        LD      A,(scan_index)
        LD      DE,OPDIR
        CALL    entry_at
        CALL    is_item
        JP      Z,refresh_next
        PUSH    HL
        LD      A,(refresh_count)
        LD      DE,(refresh_dir)
        CALL    entry_at
        EX      DE,HL
        POP     HL
        LD      BC,32
        LDIR
        LD      A,(refresh_count)
        INC     A
        LD      (refresh_count),A
refresh_next:
        LD      A,(scan_index)
        INC     A
        LD      (scan_index),A
        CP      64
        JP      C,refresh_loop
        LD      HL,(refresh_panel)
        LD      BC,192
        ADD     HL,BC
        LD      BC,70
        CALL    zero_mem
        LD      HL,(refresh_panel)
        LD      BC,PCOUNT
        ADD     HL,BC
        LD      A,(refresh_count)
        LD      (HL),A
        CALL    disk_free_kb
        LD      HL,(refresh_panel)
        LD      BC,PFREE
        ADD     HL,BC
        LD      (HL),E
        INC     HL
        LD      (HL),D
        JP      refresh_guard_restore
refresh_failed:
        ; Do not leave an old listing selectable after a failed refresh.
        LD      HL,(refresh_panel)
        LD      DE,192
        ADD     HL,DE
        LD      BC,70
        CALL    zero_mem
        LD      HL,(refresh_panel)
        LD      DE,PERROR
        ADD     HL,DE
        LD      A,(io_code)
        LD      (HL),A
refresh_guard_restore:
        LD      HL,(refresh_saved_sp)
        LD      (io_sp),HL
        LD      HL,(refresh_saved_resume)
        LD      (io_resume),HL
        RET
disk_free_kb:
        ; Standard bitmap: free blocks * (multiplier+1) * 256 / 1024.
        LD      HL,SECTOR
        LD      BC,15
        LD      DE,256
        CALL    raw_read
        LD      HL,(SECTOR+4)
        LD      DE,(SECTOR+2)
        OR      A
        SBC     HL,DE
        JP      C,disk_free_unknown
        LD      B,H
        LD      C,L
        LD      A,(SECTOR+255)
        INC     A
        LD      E,A
        LD      D,0
        LD      HL,0
disk_free_multiply:
        ADD     HL,BC
        JP      NC,disk_free_no_carry
        INC     D
disk_free_no_carry:
        DEC     E
        JP      NZ,disk_free_multiply
        SRL     D
        RR      H
        RR      L
        SRL     D
        RR      H
        RR      L
        EX      DE,HL
        RET
disk_free_unknown:
        LD      DE,0
        RET
update_screen:
        LD      A,(screen_dirty)
        OR      A
        JP      NZ,update_full_screen
        XOR     A
        LD      (details_dirty),A
        LD      HL,panel_left
        LD      DE,LEFTDIR
        LD      IX,cached_left
        CALL    update_panel
        LD      A,40
        LD      HL,panel_right
        LD      DE,RIGHTDIR
        LD      IX,cached_right
        CALL    update_panel
        LD      A,(details_dirty)
        OR      A
        CALL    NZ,draw_details
        LD      A,(active)
        LD      (cached_active),A
        RET
update_full_screen:
        CALL    draw_screen
        LD      HL,panel_left
        LD      (display_panel),HL
        LD      HL,cached_left
        LD      (display_cache),HL
        CALL    cache_panel
        LD      HL,panel_right
        LD      (display_panel),HL
        LD      HL,cached_right
        LD      (display_cache),HL
        CALL    cache_panel
        LD      A,(active)
        LD      (cached_active),A
        XOR     A
        LD      (screen_dirty),A
        RET
update_panel:
        LD      (display_x),A
        LD      (display_panel),HL
        LD      (display_dir),DE
        PUSH    IX
        POP     DE
        LD      (display_cache),DE
        CALL    adjust_panel_top
        LD      A,(cached_active)
        LD      HL,active
        CP      (HL)
        CALL    NZ,paint_path
        LD      HL,(display_cache)
        INC     HL
        LD      B,(HL)
        INC     B
        JR      Z,update_refreshed_panel
        DEC     B
        LD      HL,(display_panel)
        LD      DE,PTOP
        ADD     HL,DE
        LD      A,(HL)
        CP      B
        JP      NZ,update_scrolled_panel
        LD      (display_index),A
        LD      A,3
        LD      (display_y),A
update_marks:
        LD      HL,(display_panel)
        LD      DE,192
        ADD     HL,DE
        LD      A,(display_index)
        LD      E,A
        LD      D,0
        ADD     HL,DE
        LD      B,(HL)
        LD      HL,(display_cache)
        INC     HL
        INC     HL
        ADD     HL,DE
        LD      A,(HL)
        CP      B
        CALL    NZ,update_mark_row
        LD      A,(display_index)
        INC     A
        LD      (display_index),A
        LD      A,(display_y)
        INC     A
        LD      (display_y),A
marks_limit:
        CP      3+ROWS
        JP      C,update_marks
        CALL    update_cursor_attributes
        JP      cache_panel
update_refreshed_panel:
        LD      HL,(display_panel)
        LD      DE,(display_dir)
        LD      A,(display_x)
        CALL    draw_panel
        LD      A,1
        LD      (details_dirty),A
        JP      cache_panel
update_scrolled_panel:
        LD      A,1
        LD      (details_dirty),A
        CALL    draw_panel_available
        JP      cache_panel
cache_panel:
        LD      HL,(display_panel)
        LD      BC,PCURSOR
        ADD     HL,BC
        LD      DE,(display_cache)
        LD      BC,2
        LDIR
        LD      HL,(display_panel)
        LD      BC,192
        ADD     HL,BC
        LD      BC,64
        LDIR
        RET
update_cursor_attributes:
        LD      HL,(display_panel)
        LD      DE,PCURSOR
        ADD     HL,DE
        LD      B,(HL)
        LD      HL,(display_cache)
        LD      A,(HL)
        CP      B
        JP      NZ,update_cursor_changed
        LD      A,(cached_active)
        LD      HL,active
        CP      (HL)
        RET     Z
update_cursor_changed:
        LD      A,1
        LD      (details_dirty),A
        LD      A,(display_x)
        LD      B,A
        LD      A,(cached_active)
        CALL    pane_column
        CP      B
        JP      NZ,update_new_cursor
        LD      HL,(display_cache)
        LD      A,(HL)
        LD      C,0
        CALL    paint_index
update_new_cursor:
        LD      A,(display_x)
        LD      B,A
        LD      A,(active)
        CALL    pane_column
        CP      B
        RET     NZ
        LD      HL,(display_panel)
        LD      DE,PCURSOR
        ADD     HL,DE
        LD      A,(HL)
        LD      C,1
        JP      paint_index
pane_column:
        OR      A
        RET     Z
        LD      A,40
        RET
paint_index:
        LD      (paint_item),A
        LD      A,C
        LD      (paint_value),A
        LD      HL,(display_panel)
        LD      DE,PCOUNT
        ADD     HL,DE
        LD      A,(paint_item)
        CP      (HL)
        RET     NC
        INC     HL
        INC     HL
        SUB     (HL)
paint_limit:
        CP      ROWS
        RET     NC
        ADD     A,3
        LD      (display_y),A
        LD      A,(paint_value)
        JP      row_attribute
row_attribute:
        LD      (paint_value),A
        PUSH    AF
        PUSH    BC
        PUSH    DE
        PUSH    HL
        LD      A,(display_x)
        LD      L,A
        LD      A,(display_y)
        LD      H,A
        LD      DE,0127h
        LD      C,2
        LD      A,(paint_value)
        SVC     6Bh
        POP     HL
        POP     DE
        POP     BC
        POP     AF
        RET
paint_path:
        LD      A,(active)
        CALL    pane_column
        LD      B,A
        LD      A,(display_x)
        LD      L,A
        LD      H,1
        CP      B
        LD      A,0
        JR      NZ,paint_path_attr
        INC     A
paint_path_attr:
        LD      DE,0127h
        LD      C,2
        SVC     6Bh
        RET
screen_dirty: DB 1
status_transient: DB 0
version_message: DB "TwinFiler M25 v0.4",0
details_dirty: DB 0
cached_active: DB 0
display_cache: DW 0
paint_item: DB 0
paint_value: DB 0
cached_left: DS 66
cached_right: DS 66

draw_screen:
        XOR     A
        SVC     70h
        LD      HL,panel_left
        LD      DE,LEFTDIR
        XOR     A
        CALL    draw_panel
        LD      HL,panel_right
        LD      DE,RIGHTDIR
        LD      A,40
        CALL    draw_panel
        LD      HL,0127h
        LD      A,4
        LD      (text_color),A
separator_count:
        LD      B,22
separator_row:
        CALL    position
        LD      DE,separator
        CALL    puts
        INC     H
        DJNZ    separator_row
        CALL    draw_details
        LD      A,(help_visible)
        OR      A
        RET     Z
        JP      draw_help
draw_details:
        LD      A,7
        LD      (text_color),A
        CALL    blank_line
        XOR     A
        LD      (line_buffer+79),A
        CALL    selected_entry
        JP      Z,details_show
        LD      HL,item
        LD      (display_entry),HL
        LD      HL,item_name
        LD      DE,line_buffer
        LD      B,16
        CALL    fit_text
        LD      A,' '
        LD      (DE),A
        LD      A,(item)
        CALL    type_text
        LD      DE,line_buffer+17
        LD      BC,3
        LDIR
        LD      A,(item)
        CP      0Fh
        JR      Z,details_date
        CALL    display_size
        CALL    decimal24
        LD      HL,number_buffer
        LD      DE,line_buffer+22
        LD      BC,7
        LDIR
details_date:
        LD      HL,item+26
        CALL    format_date
        LD      HL,date_text
        LD      DE,line_buffer+36
        LD      BC,14
        LDIR
        LD      A,(item)
        CP      1
        JR      NZ,details_protect
        LD      HL,load_label
        LD      DE,line_buffer+51
        CALL    str_copy
        DEC     DE
        LD      HL,(item+22)
        CALL    hex_word
        LD      HL,exec_label
        LD      DE,line_buffer+60
        CALL    str_copy
        DEC     DE
        LD      HL,(item+24)
        CALL    hex_word
details_protect:
        LD      A,(item+18)
        AND     1
        JP      Z,details_show
        LD      HL,prot_label
        LD      DE,line_buffer+74
        LD      BC,4
        LDIR
details_show:
        LD      HL,0
        CALL    position
        LD      DE,line_buffer
        JP      puts
adjust_panel_top:
        PUSH    HL
        LD      BC,PCURSOR
        ADD     HL,BC
        LD      A,(HL)
        INC     HL
        CP      (HL)
        JP      NC,draw_panel_top_check
        LD      (HL),A
draw_panel_top_check:
        SUB     (HL)
top_limit:
        CP      ROWS
        JP      C,draw_panel_top_ok
        LD      A,(HL)
top_add:
        ADD     A,ROWS
        LD      B,A
        DEC     HL
        LD      A,(HL)
top_sub:
        SUB     ROWS-1
        INC     HL
        LD      (HL),A
draw_panel_top_ok:
        POP     HL
        RET
draw_panel:
        LD      (display_x),A
        LD      A,4
        LD      (text_color),A
        LD      (display_panel),HL
        LD      (display_dir),DE
        CALL    adjust_panel_top
        CALL    blank_line
        LD      HL,(display_panel)
        LD      DE,line_buffer
        LD      B,39
        CALL    fit_text
        LD      HL,line_buffer+39
        LD      (HL),0
        OR      A
        SBC     HL,DE
        JR      Z,draw_path_position
        LD      B,L
        LD      A,' '
draw_path_spaces:
        LD      (DE),A
        INC     DE
        DJNZ    draw_path_spaces
draw_path_position:
        LD      A,(display_x)
        LD      L,A
        LD      H,1
        CALL    position
        LD      DE,line_buffer
        CALL    puts
        CALL    paint_path
        CALL    draw_summary
        LD      HL,(display_panel)
        LD      BC,PERROR
        ADD     HL,BC
        LD      A,(HL)
        OR      A
        JP      Z,draw_panel_available
        CALL    draw_panel_available
        LD      HL,(display_panel)
        LD      BC,PERROR
        ADD     HL,BC
        LD      A,(HL)
        LD      HL,io_panel_digits
        CALL    io_hex
        LD      A,(display_x)
        LD      L,A
        LD      H,3
        CALL    position
        LD      DE,io_panel_message
        CALL    puts
        LD      A,(display_x)
        LD      L,A
        LD      H,5
        CALL    position
        LD      DE,io_panel_help
        JP      puts
draw_panel_available:
        LD      A,3
        LD      (display_y),A
        LD      HL,(display_panel)
        LD      DE,PTOP
        ADD     HL,DE
        LD      A,(HL)
        LD      (display_index),A
draw_panel_row:
        CALL    draw_one_row
draw_row_next:
        LD      A,(display_index)
        INC     A
        LD      (display_index),A
        LD      A,(display_y)
        INC     A
        LD      (display_y),A
draw_limit:
        CP      3+ROWS
        JP      C,draw_panel_row
        RET
draw_empty_row:
        XOR     A
        CALL    row_attribute
        CALL    blank_line
        XOR     A
        LD      (line_buffer+39),A
        LD      A,7
        LD      (text_color),A
        LD      A,(display_x)
        LD      L,A
        LD      A,(display_y)
        LD      H,A
        CALL    position
        LD      DE,line_buffer
        JP      puts
draw_one_row:
        LD      HL,(display_panel)
        LD      DE,PCOUNT
        ADD     HL,DE
        LD      A,(display_index)
        CP      (HL)
        JP      NC,draw_empty_row
        PUSH    AF
        XOR     A
        CALL    row_attribute
        POP     AF
        LD      DE,(display_dir)
        CALL    entry_at
        LD      (display_entry),HL
        CALL    blank_line
        LD      HL,(display_panel)
        LD      DE,192
        ADD     HL,DE
        LD      A,(display_index)
        LD      E,A
        LD      D,0
        ADD     HL,DE
        LD      A,(HL)
        OR      A
        JP      Z,draw_row_name
        LD      A,'*'
        LD      (line_buffer),A
draw_row_name:
        LD      A,(line_buffer)
        CP      '*'
        LD      A,6
        JR      Z,draw_row_color
        LD      HL,(display_entry)
        LD      A,(HL)
        CP      0Fh
        LD      A,5
        JR      Z,draw_row_color
        LD      A,7
draw_row_color:
        LD      (text_color),A
        LD      HL,(display_entry)
        INC     HL
        LD      DE,line_buffer+1
        LD      B,16
        CALL    fit_text
        ; fit_text placed a NUL; restore padding before adding fields.
        LD      A,' '
        LD      (DE),A
        LD      HL,(display_entry)
        LD      A,(HL)
        CALL    type_text
        LD      DE,line_buffer+18
        LD      BC,3
        LDIR
        LD      HL,(display_entry)
        LD      A,(HL)
        CP      0Fh
        JP      Z,draw_row_date
        CALL    display_size
        CALL    decimal24
        LD      HL,number_buffer
        LD      DE,line_buffer+22
        LD      BC,7
        LDIR
draw_row_date:
        LD      HL,(display_entry)
        LD      DE,26
        ADD     HL,DE
        CALL    format_date
        LD      HL,date_text
        LD      DE,line_buffer+30
        LD      BC,8
        LDIR
        LD      HL,(display_entry)
        LD      DE,18
        ADD     HL,DE
        BIT     0,(HL)
        JP      Z,draw_row_unlocked
        LD      A,'P'
        LD      (line_buffer+38),A
draw_row_unlocked:
        XOR     A
        LD      (line_buffer+39),A
        LD      A,(display_x)
        LD      L,A
        LD      A,(display_y)
        LD      H,A
        CALL    position
        LD      DE,line_buffer
        CALL    puts
        LD      HL,(display_panel)
        LD      DE,PCURSOR
        ADD     HL,DE
        LD      A,(display_index)
        CP      (HL)
        JP      NZ,draw_one_row_done
        LD      A,(active)
        OR      A
        LD      A,(display_x)
        JP      Z,draw_highlight_left
        CP      40
        JP      NZ,draw_one_row_done
        JP      draw_highlight
draw_highlight_left:
        OR      A
        JP      NZ,draw_one_row_done
draw_highlight:
        LD      L,A
        LD      A,(display_y)
        LD      H,A
        LD      E,39
        LD      D,1
        LD      C,2
        LD      A,1
        SVC     6Bh
draw_one_row_done:
        RET
type_text:
        CP      1
        LD      HL,type_obj
        RET     Z
        CP      2
        LD      HL,type_btx
        RET     Z
        CP      3
        LD      HL,type_bsd
        RET     Z
        CP      4
        LD      HL,type_brd
        RET     Z
        CP      0Fh
        LD      HL,type_dir
        RET     Z
        LD      HL,type_unknown
        RET
decimal24:
        ; D:HL -> seven right-aligned decimal columns + NUL.
        LD      IX,decimal_powers
        LD      IY,number_buffer
        LD      A,7
        LD      (decimal_left),A
        XOR     A
        LD      (decimal_seen),A
decimal_digit_loop:
        LD      C,(IX+0)
        LD      B,(IX+1)
        LD      E,(IX+2)
        XOR     A
        LD      (decimal_digit),A
decimal_subtract:
        OR      A
        SBC     HL,BC
        LD      A,D
        SBC     A,E
        JP      C,decimal_restore
        LD      D,A
        LD      A,(decimal_digit)
        INC     A
        LD      (decimal_digit),A
        JP      decimal_subtract
decimal_restore:
        ADD     HL,BC
        LD      A,(decimal_digit)
        OR      A
        JP      NZ,decimal_nonzero
        LD      A,(decimal_seen)
        OR      A
        JP      NZ,decimal_zero
        LD      A,(decimal_left)
        CP      1
        JP      Z,decimal_zero
        LD      A,' '
        JP      decimal_store
decimal_nonzero:
        LD      A,1
        LD      (decimal_seen),A
        LD      A,(decimal_digit)
        ADD     A,'0'
        JP      decimal_store
decimal_zero:
        LD      A,'0'
decimal_store:
        LD      (IY+0),A
        INC     IY
        INC     IX
        INC     IX
        INC     IX
        LD      A,(decimal_left)
        DEC     A
        LD      (decimal_left),A
        JP      NZ,decimal_digit_loop
        LD      (IY+0),0
        RET
hex_word:
        LD      A,H
        CALL    hex_byte
        LD      A,L
hex_byte:
        PUSH    AF
        RRCA
        RRCA
        RRCA
        RRCA
        CALL    hex_nibble
        POP     AF
hex_nibble:
        AND     15
        ADD     A,'0'
        CP      '9'+1
        JP      C,hex_emit
        ADD     A,7
hex_emit:
        JP      emit_char
decimal_powers:
        DB      40h,42h,0Fh,0A0h,86h,1,10h,27h,0,0E8h,3,0,100,0,0,10,0,0,1,0,0
refresh_count:  DB 0
refresh_saved_sp: DW 0
refresh_saved_resume: DW 0
display_entry:  DW 0
decimal_left:   DB 0
decimal_seen:   DB 0
decimal_digit:  DB 0
initial_left:   DB "FD1:/",0
input_default: DW 0
help_visible: DB 0
text_color: DB 7
separator: DB "|",0
empty:          DB 0
free_label: ; Shift-JIS message, generated from messages.json
        DB 020h,04Bh,042h,020h,08Bh,0F3h,082h,0ABh,000h
; end message: free_label
type_obj:       DB "OBJ"
type_btx:       DB "BTX"
type_bsd:       DB "BSD"
type_brd:       DB "BRD"
type_dir:       DB "DIR"
type_unknown:   DB "???"
key_help1: ; Shift-JIS message, generated from messages.json
        DB 043h,03Ah,083h,052h,083h,073h,081h,05Bh,020h,04Dh,03Ah,088h,0DAh,093h,0AEh,020h
        DB 04Bh,03Ah,08Dh,0ECh,090h,0ACh,020h,044h,03Ah,08Dh,0EDh,08Fh,09Ch,020h,052h,03Ah
        DB 089h,0FCh,096h,0BCh,020h,041h,03Ah,095h,0DBh,08Ch,0ECh,020h,054h,03Ah,093h,0FAh
        DB 08Eh,09Eh,020h,04Ch,03Ah,08Fh,0EAh,08Fh,08Ah,020h,046h,03Ah,08Dh,058h,090h,056h
        DB 020h,049h,03Ah,08Fh,0EEh,095h,0F1h,000h
; end message: key_help1
key_help2: ; Shift-JIS message, generated from messages.json
        DB 054h,077h,069h,06Eh,046h,069h,06Ch,065h,072h,020h,04Dh,032h,035h,020h,08Dh,0B6h
        DB 089h,045h,03Ah,090h,0D8h,091h,0D6h,020h,08Fh,0E3h,089h,0BAh,03Ah,088h,0DAh,093h
        DB 0AEh,020h,08Bh,0F3h,094h,092h,03Ah,091h,049h,091h,0F0h,020h,056h,03Ah,089h,0E6h
        DB 091h,09Ch,020h,051h,03Ah,08Fh,049h,097h,0B9h,020h,053h,048h,049h,046h,054h,02Bh
        DB 051h,03Ah,08Fh,0EAh,08Fh,08Ah,095h,0DBh,08Eh,09Dh,000h
; end message: key_help2
msg_copy_directory: ; Shift-JIS message, generated from messages.json
        DB 083h,052h,083h,073h,081h,05Bh,090h,0E6h,083h,074h,083h,048h,083h,08Bh,083h,05Fh
        DB 020h,028h,053h,048h,049h,046h,054h,02Bh,042h,052h,045h,041h,04Bh,082h,0C5h,092h
        DB 086h,08Eh,07Eh,029h,03Ah,000h
; end message: msg_copy_directory
msg_destination: ; Shift-JIS message, generated from messages.json
        DB 088h,0DAh,093h,0AEh,090h,0E6h,082h,0CCh,096h,0BCh,091h,04Fh,020h,028h,053h,048h
        DB 049h,046h,054h,02Bh,042h,052h,045h,041h,04Bh,082h,0C5h,092h,086h,08Eh,07Eh,029h
        DB 03Ah,000h
; end message: msg_destination
copying_text: ; Shift-JIS message, generated from messages.json
        DB 083h,052h,083h,073h,081h,05Bh,092h,086h,020h,000h
; end message: copying_text
moving_text: ; Shift-JIS message, generated from messages.json
        DB 088h,0DAh,093h,0AEh,092h,086h,020h,020h,020h,000h
; end message: moving_text
msg_move_dir: ; Shift-JIS message, generated from messages.json
        DB 094h,07Ah,089h,0BAh,082h,0E0h,088h,0DAh,093h,0AEh,082h,0B5h,082h,0DCh,082h,0B7h
        DB 082h,0A9h,03Fh,020h,059h,03Ah,08Eh,0C0h,08Dh,073h,020h,053h,03Ah,083h,058h,083h
        DB 04Ch,083h,062h,083h,076h,020h,058h,03Ah,092h,086h,08Eh,07Eh,000h
; end message: msg_move_dir
msg_path: ; Shift-JIS message, generated from messages.json
        DB 090h,0E2h,091h,0CEh,083h,070h,083h,058h,020h,028h,046h,044h,031h,03Ah,02Fh,020h
        DB 045h,04Dh,04Dh,03Ah,02Fh,020h,048h,044h,031h,03Ah,02Fh,081h,060h,048h,044h,034h
        DB 03Ah,02Fh,029h,03Ah,000h
; end message: msg_path
msg_mkdir: ; Shift-JIS message, generated from messages.json
        DB 090h,056h,082h,0B5h,082h,0A2h,083h,074h,083h,048h,083h,08Bh,083h,05Fh,096h,0BCh
        DB 020h,028h,031h,036h,083h,06Fh,083h,043h,083h,067h,088h,0C8h,093h,0E0h,029h,03Ah
        DB 000h
; end message: msg_mkdir
msg_rename: ; Shift-JIS message, generated from messages.json
        DB 090h,056h,082h,0B5h,082h,0A2h,096h,0BCh,091h,04Fh,020h,028h,031h,036h,083h,06Fh
        DB 083h,043h,083h,067h,088h,0C8h,093h,0E0h,029h,03Ah,000h
; end message: msg_rename
msg_protect: ; Shift-JIS message, generated from messages.json
        DB 08Fh,091h,08Dh,09Eh,095h,0DBh,08Ch,0ECh,020h,030h,03Ah,089h,0F0h,08Fh,09Ch,020h
        DB 031h,03Ah,090h,0DDh,092h,0E8h,020h,028h,091h,049h,091h,0F0h,08Dh,080h,096h,0DAh
        DB 082h,0DCh,082h,0BDh,082h,0CDh,083h,04Ah,081h,05Bh,083h,05Ch,083h,08Bh,088h,0CAh
        DB 092h,075h,029h,03Ah,000h
; end message: msg_protect
msg_time: ; Shift-JIS message, generated from messages.json
        DB 093h,0FAh,08Eh,09Eh,020h,059h,059h,04Dh,04Dh,044h,044h,048h,048h,04Dh,04Dh,020h
        DB 028h,094h,04Eh,030h,030h,081h,060h,039h,039h,081h,045h,095h,0AAh,092h,050h,088h
        DB 0CAh,029h,03Ah,000h
; end message: msg_time
msg_delete: ; Shift-JIS message, generated from messages.json
        DB 091h,049h,091h,0F0h,08Dh,080h,096h,0DAh,082h,0F0h,08Dh,0EDh,08Fh,09Ch,082h,0B5h
        DB 082h,0DCh,082h,0B7h,082h,0A9h,03Fh,020h,059h,03Ah,08Eh,0C0h,08Dh,073h,020h,082h
        DB 0BBh,082h,0CCh,091h,0BCh,03Ah,08Eh,0E6h,08Fh,0C1h,000h
; end message: msg_delete
msg_overwrite: ; Shift-JIS message, generated from messages.json
        DB 093h,0AFh,096h,0BCh,083h,074h,083h,040h,083h,043h,083h,08Bh,082h,0A0h,082h,0E8h
        DB 081h,042h,059h,03Ah,08Fh,0E3h,08Fh,091h,082h,0ABh,020h,053h,03Ah,083h,058h,083h
        DB 04Ch,083h,062h,083h,076h,020h,058h,03Ah,092h,086h,08Eh,07Eh,000h
; end message: msg_overwrite
msg_merge: ; Shift-JIS message, generated from messages.json
        DB 093h,0AFh,096h,0BCh,083h,074h,083h,048h,083h,08Bh,083h,05Fh,082h,0A0h,082h,0E8h
        DB 081h,042h,059h,03Ah,094h,07Ah,089h,0BAh,082h,0F0h,093h,09Dh,08Dh,087h,020h,053h
        DB 03Ah,083h,058h,083h,04Ch,083h,062h,083h,076h,020h,058h,03Ah,092h,086h,08Eh,07Eh
        DB 000h
; end message: msg_merge
msg_recursive_copy: ; Shift-JIS message, generated from messages.json
        DB 094h,07Ah,089h,0BAh,082h,0E0h,083h,052h,083h,073h,081h,05Bh,082h,0B5h,082h,0DCh
        DB 082h,0B7h,082h,0A9h,03Fh,020h,059h,03Ah,08Eh,0C0h,08Dh,073h,020h,053h,03Ah,083h
        DB 058h,083h,04Ch,083h,062h,083h,076h,020h,058h,03Ah,092h,086h,08Eh,07Eh,000h
; end message: msg_recursive_copy
msg_recursive_delete: ; Shift-JIS message, generated from messages.json
        DB 094h,07Ah,089h,0BAh,082h,0E0h,08Dh,0EDh,08Fh,09Ch,082h,0B5h,082h,0DCh,082h,0B7h
        DB 082h,0A9h,03Fh,020h,059h,03Ah,08Eh,0C0h,08Dh,073h,020h,053h,03Ah,083h,058h,083h
        DB 04Ch,083h,062h,083h,076h,020h,058h,03Ah,092h,086h,08Eh,07Eh,000h
; end message: msg_recursive_delete
msg_unlock: ; Shift-JIS message, generated from messages.json
        DB 08Fh,091h,08Dh,09Eh,095h,0DBh,08Ch,0ECh,082h,0A0h,082h,0E8h,081h,042h,059h,03Ah
        DB 089h,0F0h,08Fh,09Ch,082h,0B5h,082h,0C4h,091h,0B1h,08Dh,073h,020h,053h,03Ah,083h
        DB 058h,083h,04Ch,083h,062h,083h,076h,020h,058h,03Ah,092h,086h,08Eh,07Eh,000h
; end message: msg_unlock
msg_self: ; Shift-JIS message, generated from messages.json
        DB 08Eh,0A9h,095h,0AAh,08Eh,0A9h,090h,067h,082h,0E2h,094h,07Ah,089h,0BAh,082h,0D6h
        DB 082h,0CDh,083h,052h,083h,073h,081h,05Bh,082h,0C5h,082h,0ABh,082h,0DCh,082h,0B9h
        DB 082h,0F1h,081h,042h,089h,0BDh,082h,0A9h,083h,04Ch,081h,05Bh,082h,0C5h,096h,0DFh
        DB 082h,0E9h,000h
; end message: msg_self
msg_collision: ; Shift-JIS message, generated from messages.json
        DB 093h,0AFh,096h,0BCh,08Dh,080h,096h,0DAh,082h,0AAh,082h,0A0h,082h,0E9h,082h,0A9h
        DB 081h,041h,08Eh,0EDh,097h,0DEh,082h,0AAh,088h,0D9h,082h,0C8h,082h,0E8h,082h,0DCh
        DB 082h,0B7h,081h,042h,089h,0BDh,082h,0A9h,083h,04Ch,081h,05Bh,082h,0C5h,096h,0DFh
        DB 082h,0E9h,000h
; end message: msg_collision
msg_changed: ; Shift-JIS message, generated from messages.json
        DB 083h,074h,083h,048h,083h,08Bh,083h,05Fh,093h,0E0h,097h,065h,081h,045h,08Bh,04Ch
        DB 098h,05Eh,08Ch,060h,08Eh,0AEh,082h,0AAh,095h,0CFh,082h,0EDh,082h,0E8h,082h,0DCh
        DB 082h,0B5h,082h,0BDh,081h,042h,089h,0BDh,082h,0A9h,083h,04Ch,081h,05Bh,082h,0C5h
        DB 096h,0DFh,082h,0E9h,000h
; end message: msg_changed
msg_type: ; Shift-JIS message, generated from messages.json
        DB 096h,0A2h,091h,0CEh,089h,09Eh,082h,0CCh,083h,074h,083h,040h,083h,043h,083h,08Bh
        DB 08Ch,060h,08Eh,0AEh,081h,045h,083h,054h,083h,043h,083h,059h,082h,0C5h,082h,0B7h
        DB 081h,042h,089h,0BDh,082h,0A9h,083h,04Ch,081h,05Bh,082h,0C5h,096h,0DFh,082h,0E9h
        DB 000h
; end message: msg_type
msg_bad_path: ; Shift-JIS message, generated from messages.json
        DB 083h,070h,083h,058h,082h,0AAh,095h,073h,090h,0B3h,082h,0A9h,092h,0B7h,082h,0B7h
        DB 082h,0ACh,082h,0DCh,082h,0B7h,081h,042h,090h,0E2h,091h,0CEh,083h,070h,083h,058h
        DB 082h,0F0h,08Eh,077h,092h,0E8h,081h,042h,089h,0BDh,082h,0A9h,083h,04Ch,081h,05Bh
        DB 082h,0C5h,096h,0DFh,082h,0E9h,000h
; end message: msg_bad_path
msg_bad_input: ; Shift-JIS message, generated from messages.json
        DB 096h,0BCh,091h,04Fh,081h,045h,092h,06Ch,082h,0AAh,095h,073h,090h,0B3h,082h,0C5h
        DB 082h,0B7h,081h,042h,096h,0BCh,091h,04Fh,082h,0CDh,031h,081h,060h,031h,036h,083h
        DB 06Fh,083h,043h,083h,067h,081h,041h,02Ah,020h,03Fh,095h,073h,089h,0C2h,081h,042h
        DB 089h,0BDh,082h,0A9h,083h,04Ch,081h,05Bh,082h,0C5h,096h,0DFh,082h,0E9h,000h
; end message: msg_bad_input
msg_bad_date: ; Shift-JIS message, generated from messages.json
        DB 093h,0FAh,08Eh,09Eh,082h,0AAh,095h,073h,090h,0B3h,082h,0C5h,082h,0B7h,081h,042h
        DB 059h,059h,04Dh,04Dh,044h,044h,048h,048h,04Dh,04Dh,082h,0C5h,093h,0FCh,097h,0CDh
        DB 081h,042h,089h,0BDh,082h,0A9h,083h,04Ch,081h,05Bh,082h,0C5h,096h,0DFh,082h,0E9h
        DB 000h
; end message: msg_bad_date
msg_depth: ; Shift-JIS message, generated from messages.json
        DB 083h,074h,083h,048h,083h,08Bh,083h,05Fh,08Ah,04Bh,091h,077h,082h,0CCh,08Fh,0E3h
        DB 08Ch,0C0h,028h,031h,030h,029h,082h,0C5h,082h,0B7h,081h,042h,089h,0BDh,082h,0A9h
        DB 083h,04Ch,081h,05Bh,082h,0C5h,096h,0DFh,082h,0E9h,000h
; end message: msg_depth
msg_cancel: ; Shift-JIS message, generated from messages.json
        DB 08Fh,088h,097h,09Dh,092h,086h,092h,066h,081h,042h,088h,0EAh,08Eh,09Eh,083h,074h
        DB 083h,040h,083h,043h,083h,08Bh,07Eh,046h,078h,078h,078h,078h,082h,0AAh,08Eh,063h
        DB 082h,0E9h,08Fh,0EAh,08Dh,087h,082h,0A0h,082h,0E8h,081h,042h,089h,0BDh,082h,0A9h
        DB 083h,04Ch,081h,05Bh,082h,0C5h,096h,0DFh,082h,0E9h,000h
; end message: msg_cancel

initial_paths:
        LD      (io_sp),SP
        LD      HL,initial_path_failed
        LD      (io_resume),HL
        SVC     2Ah
        LD      A,B
        OR      A
        JP      Z,initial_path_failed
        CP      PATHMAX-1
        JP      NC,initial_path_failed
        LD      H,D
        LD      L,E
        LD      DE,input
        LD      C,B
        LD      B,0
        LDIR
        XOR     A
        LD      (DE),A
        CALL    validate_path
        JP      C,initial_path_failed
        LD      HL,input
        LD      DE,original_path
        CALL    str_copy
        LD      HL,original_path
        JP      initial_path_store
initial_path_failed:
        LD      HL,initial_left
initial_path_store:
        LD      DE,panel_left
        CALL    str_copy
        LD      HL,panel_left
        LD      DE,panel_right
        JP      str_copy
show_progress:
        LD      DE,copying_text
        LD      A,(operation)
        CP      5
        JP      NZ,progress_prefix
        LD      DE,moving_text
progress_prefix:
        CALL    show_status
        LD      HL,src_file
        LD      DE,line_buffer
        LD      B,70
        CALL    fit_text
        LD      DE,line_buffer
        JP      puts

screen_patch_layout:
        LD      A,(05E7h)
screen_layout_bottom:
        LD      (status_position+2),A
        LD      (input_field_position+2),A
        LD      (input_default_position+2),A
        LD      (help_second_position+2),A
        DEC     A
        LD      (input_prompt_position+2),A
        LD      (help_first_position+2),A
        LD      (message_position+2),A
        SUB     3
        LD      (page_up_rows+1),A
        LD      (page_down_rows+1),A
        LD      (paint_limit+1),A
        LD      (top_limit+1),A
        LD      (top_add+1),A
        DEC     A
        LD      (top_sub+1),A
        ADD     A,4
        LD      (marks_limit+1),A
        LD      (draw_limit+1),A
        DEC     A
        LD      (separator_count+1),A
        RET

display_size:
        LD      HL,(display_entry)
        LD      A,(HL)
        LD      DE,20
        ADD     HL,DE
        LD      E,(HL)
        INC     HL
        LD      D,(HL)
        EX      DE,HL
        LD      D,0
        CP      4
        RET     NZ
        LD      B,5
display_brd_size:
        ADD     HL,HL
        RL      D
        DJNZ    display_brd_size
        RET
load_label: ; Shift-JIS message, generated from messages.json
        DB 093h,0C7h,08Dh,09Eh,03Ah,000h
; end message: load_label
exec_label: ; Shift-JIS message, generated from messages.json
        DB 08Eh,0C0h,08Dh,073h,03Ah,000h
; end message: exec_label
prot_label: ; Shift-JIS message, generated from messages.json
        DB 095h,0DBh,08Ch,0ECh
; end message: prot_label

update_mark_row:
        CALL    draw_one_row
        JP      draw_summary
draw_summary:
        LD      A,4
        LD      (text_color),A
        CALL    blank_line
        LD      HL,(display_panel)
        LD      BC,PFREE
        ADD     HL,BC
        LD      E,(HL)
        INC     HL
        LD      D,(HL)
        EX      DE,HL
        LD      D,0
        CALL    decimal24
        LD      HL,number_buffer
        LD      DE,line_buffer+18
        CALL    str_copy
        DEC     DE
        LD      HL,free_label
        CALL    str_copy
        LD      HL,(display_panel)
        LD      BC,PERROR
        ADD     HL,BC
        LD      A,(HL)
        OR      A
        JP      Z,draw_free_ready
        LD      HL,summary_unknown
        LD      DE,line_buffer+18
        CALL    str_copy
draw_free_ready:
        LD      HL,marked_label
        LD      DE,line_buffer
        LD      BC,7
        LDIR
        LD      HL,(display_panel)
        LD      BC,192
        ADD     HL,BC
        LD      B,64
        LD      C,0
summary_count:
        LD      A,(HL)
        OR      A
        JR      Z,summary_next
        INC     C
summary_next:
        INC     HL
        DJNZ    summary_count
        LD      L,C
        LD      H,0
        LD      D,0
        CALL    decimal24
        LD      HL,number_buffer+5
        LD      DE,line_buffer+7
        LD      BC,2
        LDIR
        LD      A,'/'
        LD      (DE),A
        LD      HL,(display_panel)
        LD      DE,PCOUNT
        ADD     HL,DE
        LD      L,(HL)
        LD      H,0
        LD      D,0
        CALL    decimal24
        LD      HL,number_buffer+5
        LD      DE,line_buffer+10
        LD      BC,2
        LDIR
        LD      A,' '
        LD      (line_buffer+17),A
        LD      A,(display_x)
        LD      L,A
        LD      H,2
        CALL    position
        LD      DE,line_buffer
        CALL    puts
        RET
marked_label: ; Shift-JIS message, generated from messages.json
        DB 091h,049h,091h,0F0h,020h,020h,020h
; end message: marked_label

summary_unknown: ; Shift-JIS message, generated from messages.json
        DB 08Bh,0F3h,082h,0ABh,095h,073h,096h,0BEh,000h
; end message: summary_unknown
