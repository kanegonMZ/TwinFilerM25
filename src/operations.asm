key_left:
        XOR     A
        LD      (active),A
        JP      event_loop
key_right:
        LD      A,1
        LD      (active),A
        JP      event_loop
key_up:
        CALL    get_panel
        LD      BC,PCURSOR
        ADD     HL,BC
        LD      A,(HL)
        OR      A
        JP      Z,event_loop
        DEC     (HL)
        JP      event_loop
key_down:
        CALL    get_panel
        LD      BC,PCOUNT
        ADD     HL,BC
        LD      B,(HL)
        INC     HL
        LD      A,(HL)
        INC     A
        CP      B
        JP      NC,event_loop
        LD      (HL),A
        JP      event_loop
key_page_up:
        CALL    get_panel
        LD      BC,PCURSOR
        ADD     HL,BC
        LD      A,(HL)
page_up_rows:
        SUB     ROWS
        JP      NC,key_page_store
        XOR     A
key_page_store:
        LD      (HL),A
        JP      event_loop
key_page_down:
        CALL    get_panel
        LD      BC,PCOUNT
        ADD     HL,BC
        LD      B,(HL)
        INC     HL
        LD      A,(HL)
page_down_rows:
        ADD     A,ROWS
        CP      B
        JP      C,key_page_store
        LD      A,B
        OR      A
        JP      Z,event_loop
        DEC     A
        JP      key_page_store
key_mark:
        CALL    selected_entry
        JP      Z,event_loop
        CALL    get_panel
        PUSH    HL
        LD      BC,PCURSOR
        ADD     HL,BC
        LD      A,(HL)
        POP     HL
        LD      BC,192
        ADD     HL,BC
        LD      E,A
        LD      D,0
        ADD     HL,DE
        LD      A,(HL)
        XOR     1
        LD      (HL),A
        JP      key_down
command_unmark:
        CALL    get_panel
        LD      BC,192
        ADD     HL,BC
        LD      BC,64
        CALL    zero_mem
        JP      event_loop
key_enter:
        CALL    selected_entry
        JP      Z,event_loop
        LD      A,(item)
        CP      4
        JP      Z,command_tron
        CP      0Fh
        JP      NZ,event_loop
        CALL    get_panel
        CALL    append_directory
        CALL    refresh_active
        JP      event_loop
key_parent:
        CALL    get_panel
        CALL    parent_path
        CALL    refresh_active
        JP      event_loop
key_path:
        LD      DE,msg_path
        CALL    input_line
        JP      C,event_loop
        CALL    validate_path
        JP      C,error_path
        CALL    get_panel
        EX      DE,HL
        LD      HL,input
        CALL    str_copy
        CALL    refresh_active
        JP      event_loop
append_directory:
        ; HL=path. item_name is the child name.
        LD      (append_path),HL
        CALL    str_len
        LD      (append_length),HL
        LD      A,B
        LD      (append_old),A
        LD      HL,item_name
        CALL    str_len
        LD      A,(append_old)
        ADD     A,B
        INC     A
        CP      PATHMAX
        JP      NC,error_path
        LD      HL,item_name
        LD      DE,(append_length)
        CALL    str_copy
        DEC     DE
        LD      A,'/'
        LD      (DE),A
        INC     DE
        XOR     A
        LD      (DE),A
        RET
parent_path:
        PUSH    HL
        CALL    str_len
        DEC     HL
        LD      A,(HL)
        CP      '/'
        JP      NZ,parent_path_done
        DEC     HL
        LD      A,(HL)
        CP      ':'
        JP      Z,parent_path_done
parent_path_loop:
        LD      A,(HL)
        CP      '/'
        JP      Z,parent_path_cut
        DEC     HL
        JP      parent_path_loop
parent_path_cut:
        INC     HL
        LD      (HL),0
parent_path_done:
        POP     HL
        RET
validate_name:
        LD      HL,input
validate_name_at:
        LD      B,0
validate_name_loop:
        LD      A,(HL)
        OR      A
        JP      Z,validate_name_end
        CP      81h
        JP      C,validate_name_ascii
        CP      0A0h
        JP      C,validate_name_sjis
        CP      0E0h
        JP      C,validate_name_ascii
        CP      0FDh
        JP      NC,validate_bad
validate_name_sjis:
        INC     B
        INC     HL
        LD      A,(HL)
        CP      40h
        JP      C,validate_bad
        CP      7Fh
        JP      Z,validate_bad
        CP      0FDh
        JP      NC,validate_bad
        JP      validate_name_next
validate_name_ascii:
        CP      20h
        JP      C,validate_bad
        CP      ':'
        JP      Z,validate_bad
        CP      '/'
        JP      Z,validate_bad
        CP      5Ch
        JP      Z,validate_bad
        CP      '*'
        JP      Z,validate_bad
        CP      '?'
        JP      Z,validate_bad
        CP      22h
        JP      Z,validate_bad
validate_name_next:
        INC     HL
        INC     B
        LD      A,B
        CP      17
        JP      NC,validate_bad
        JP      validate_name_loop
validate_name_end:
        LD      A,B
        OR      A
        JP      Z,validate_bad
        CP      2
        JP      C,validate_name_dot
        JP      NZ,validate_ok
        DEC     HL
        LD      A,(HL)
        CP      '.'
        JP      NZ,validate_ok
validate_name_dot:
        DEC     HL
        LD      A,(HL)
        CP      '.'
        JP      Z,validate_bad
        JP      validate_ok
validate_ok:
        OR      A
        RET
validate_bad:
        SCF
        RET
validate_path:
        ; Absolute paths only. Reject dot segments so textual ancestry
        ; checks cannot be bypassed by ../ or device aliases.
        LD      HL,input
        CALL    str_len
        LD      A,B
        CP      PATHMAX-1
        JP      NC,validate_bad
        CP      2
        JP      C,validate_bad
        LD      HL,input
        LD      B,0
validate_path_device:
        LD      A,(HL)
        CP      ':'
        JP      Z,validate_path_colon
        CALL    upper_ascii
        LD      (HL),A
        CP      '0'
        JP      C,validate_bad
        CP      'Z'+1
        JP      NC,validate_bad
        INC     HL
        INC     B
        LD      A,B
        CP      7
        JP      NC,validate_bad
        JP      validate_path_device
validate_path_colon:
        LD      A,B
        CP      1
        JP      NZ,validate_path_root
        ; Canonicalise 1: .. 4: to FD1: .. FD4:.
        LD      A,(input)
        SUB     '1'
        CP      4
        JP      NC,validate_bad
        LD      HL,input
        CALL    str_len
        LD      D,H
        LD      E,L
        INC     DE
        INC     DE
        LD      C,B
        LD      B,0
        INC     BC
        LDDR
        LD      HL,input
        LD      (HL),'F'
        INC     HL
        LD      (HL),'D'
        LD      HL,input+3
validate_path_root:
        INC     HL
        LD      A,(HL)
        CP      '/'
        JR      Z,validate_path_segment
        ; BASIC's PWD returns DEV:NAME rather than DEV:/NAME.
        PUSH    HL
        CALL    str_len
        LD      D,H
        LD      E,L
        INC     DE
        LD      C,B
        LD      B,0
        INC     BC
        LDDR
        POP     HL
        LD      (HL),'/'
validate_path_segment:
        INC     HL
        LD      A,(HL)
        OR      A
        JR      Z,validate_path_done
        PUSH    HL
        LD      DE,item_name
        LD      B,0
validate_path_segment_copy:
        LD      A,(HL)
        OR      A
        JP      Z,validate_path_segment_end
        CP      '/'
        JP      Z,validate_path_segment_end
        LD      (DE),A
        INC     DE
        INC     HL
        INC     B
        LD      A,B
        CP      17
        JR      NC,validate_segment_long
        JP      validate_path_segment_copy
validate_segment_long:
        POP     HL
        JP      validate_bad
validate_path_segment_end:
        XOR     A
        LD      (DE),A
        LD      (path_scan),HL
        ; Validate the segment directly; do not copy the whole path
        ; out of input and back for each name.
        LD      HL,item_name
        CALL    validate_name_at
        POP     HL
        JP      C,validate_bad
        LD      HL,(path_scan)
        LD      A,(HL)
        OR      A
        JP      NZ,validate_path_segment
        LD      (HL),'/'
        INC     HL
        LD      (HL),0
validate_path_done:
        LD      HL,input
        CALL    str_len
        LD      A,B
        CP      PATHMAX
        JP      NC,validate_bad
        JP      validate_ok

command_move:
        LD      A,5
        JP      batch_command
command_copy:
        LD      A,1
        JP      batch_command
command_delete:
        LD      DE,msg_delete
        CALL    confirm_yes
        JP      NZ,event_loop
        LD      A,2
        JP      batch_command
command_protect:
        LD      DE,msg_protect
        CALL    input_line
        JP      C,event_loop
        LD      A,(input)
        SUB     '0'
        CP      2
        JP      NC,error_input
        LD      (protect_value),A
        LD      A,3
        JP      batch_command
command_time:
        LD      DE,msg_time
        CALL    input_line
        JP      C,event_loop
        CALL    parse_date
        JP      C,error_date
        LD      A,4
batch_command:
        LD      (operation),A
        CALL    operation_setup
        LD      A,(operation)
        CP      1
        JP      NZ,batch_ready
        LD      HL,dst_path
        LD      DE,msg_copy_directory
        CALL    input_line_default
        JP      C,operation_finish
        CALL    validate_path
        JP      C,error_path
        LD      HL,input
        LD      DE,dst_path
        CALL    str_copy
        LD      HL,dst_path
        CALL    select_path
batch_ready:
        XOR     A
        LD      (batch_index),A
        LD      (batch_marked),A
        CALL    get_panel
        LD      BC,192
        ADD     HL,BC
        LD      B,64
batch_count:
        LD      A,(HL)
        OR      A
        JP      Z,batch_count_next
        LD      A,1
        LD      (batch_marked),A
batch_count_next:
        INC     HL
        DJNZ    batch_count
batch_loop:
        CALL    get_panel
        PUSH    HL
        LD      BC,PCOUNT
        ADD     HL,BC
        LD      B,(HL)
        LD      A,(batch_index)
        CP      B
        POP     HL
        JP      NC,operation_finish
        LD      A,(batch_marked)
        OR      A
        JP      Z,batch_single
        LD      BC,192
        ADD     HL,BC
        LD      A,(batch_index)
        LD      C,A
        LD      B,0
        ADD     HL,BC
        LD      A,(HL)
        OR      A
        JP      Z,batch_next
        JP      batch_item
batch_single:
        LD      BC,PCURSOR
        ADD     HL,BC
        LD      A,(batch_index)
        CP      (HL)
        JP      NZ,batch_next
batch_item:
        LD      A,(batch_index)
        CALL    entry_at
        CALL    is_item
        JP      Z,batch_next
        LD      DE,item
        LD      BC,32
        LDIR
        LD      HL,item
        CALL    entry_to_name
        LD      A,(operation)
        CP      1
        JP      Z,batch_transfer
        CP      5
        JP      Z,batch_transfer
        JP      batch_dispatch
batch_transfer:
        LD      A,(operation)
        CP      1
        JP      Z,batch_copy_original
        LD      HL,item_name
        LD      DE,msg_destination
        CALL    input_line_default
        JP      C,operation_finish
        CALL    validate_name
        JP      C,error_input
        LD      HL,input
        LD      DE,copy_name
        CALL    str_copy
        JP      batch_transfer_go
batch_copy_original:
        XOR     A
        LD      (copy_name),A
batch_transfer_go:
        CALL    copy_item
batch_dispatch:
        LD      A,(operation)
        CP      2
        CALL    Z,delete_item
        LD      A,(operation)
        CP      3
        CALL    Z,protect_item
        LD      A,(operation)
        CP      4
        CALL    Z,time_item
batch_next:
        LD      A,(batch_index)
        INC     A
        LD      (batch_index),A
        CALL    check_cancel
        JP      batch_loop
operation_finish:
        CALL    copy_buffer_release
        XOR     A
        LD      (copy_name),A
        LD      SP,(ui_sp)
        CALL    clear_status
        CALL    refresh_both
        JP      event_loop

prepare_item:
        LD      HL,item
        LD      DE,transfer_item
        LD      BC,32
        LDIR
        LD      HL,item
        CALL    entry_to_name
        LD      HL,src_path
        LD      DE,src_file
        CALL    join_name
        LD      HL,dst_path
        LD      DE,dst_file
        CALL    join_name
        RET
prepare_copy_item:
        CALL    prepare_item
        LD      A,(depth)
        OR      A
        RET     NZ
        LD      A,(copy_name)
        OR      A
        RET     Z
        LD      HL,copy_name
        LD      DE,item_name
        CALL    str_copy
        LD      HL,dst_path
        LD      DE,dst_file
        JP      join_name
copy_item:
        CALL    prepare_copy_item
        CALL    reject_self_copy
        LD      A,(operation)
        CP      5
        JP      NZ,copy_directory_check
        LD      A,(transfer_item+18)
        AND     1
        JP      Z,copy_directory_check
        LD      DE,msg_unlock
        CALL    choose_ysx
        CP      'S'
        RET     Z
copy_directory_check:
        LD      A,(transfer_item)
        CP      0Fh
        JP      NZ,copy_item_confirmed
        LD      A,(depth)
        OR      A
        JP      NZ,copy_item_confirmed
        LD      DE,msg_recursive_copy
        LD      A,(operation)
        CP      5
        JP      NZ,copy_dir_confirm
        LD      DE,msg_move_dir
copy_dir_confirm:
        CALL    choose_ysx
        CP      'S'
        RET     Z
copy_item_confirmed:
        CALL    show_progress
        LD      HL,item_name
        LD      DE,target_name
        CALL    str_copy
        LD      HL,dst_path
        CALL    read_directory
        CALL    find_name
        LD      A,0
        LD      (old_present),A
        JP      Z,copy_item_no_old
        INC     A
        LD      (old_present),A
        LD      DE,old_item
        LD      BC,32
        LDIR
        LD      A,(transfer_item)
        CP      0Fh
        JP      Z,copy_item_merge
        LD      A,(old_item)
        CP      0Fh
        JP      Z,error_collision
        LD      DE,msg_overwrite
        CALL    choose_ysx
        CP      'S'
        RET     Z
        LD      A,(old_item+18)
        AND     1
        LD      (old_locked),A
        JP      Z,copy_item_no_old
        LD      DE,msg_unlock
        CALL    choose_ysx
        CP      'S'
        RET     Z
copy_item_no_old:
        CALL    show_progress
        LD      A,(transfer_item)
        CP      0Fh
        JP      Z,copy_item_mkdir
        CALL    make_temp_names
        CALL    copy_file_data
        ; Keep the temporary file unlocked through rename. Copy the
        ; full source entry once, after the final name has been assigned.
        LD      A,(old_present)
        OR      A
        JP      Z,copy_commit_new
        LD      HL,dst_file
        CALL    parse_filename
        XOR     A
        SVC     3Fh
        LD      HL,dst_file
        CALL    parse_filename
        LD      HL,backup_name
        CALL    rename_to_hl
copy_commit_new:
        LD      HL,temp_file
        CALL    parse_filename
        LD      HL,item_name
        CALL    rename_to_hl
        XOR     A
        LD      (meta_kind),A
        LD      HL,dst_path
        LD      DE,item_name
        CALL    patch_metadata
        LD      A,(old_present)
        OR      A
        JP      Z,move_source
        LD      HL,backup_file
        CALL    parse_filename
        OR      A
        SVC     3Dh
        JP      move_source
copy_item_merge:
        LD      A,(old_item)
        CP      0Fh
        JP      NZ,error_collision
        LD      DE,msg_merge
        CALL    choose_ysx
        CP      'S'
        RET     Z
        JP      copy_item_recurse
copy_item_mkdir:
        LD      HL,dst_file
        CALL    open_filename
        SVC     2Bh
copy_item_recurse:
        LD      HL,transfer_item
        LD      DE,item
        LD      BC,32
        LDIR
        CALL    walk_directory
        CALL    prepare_copy_item
        XOR     A
        LD      (meta_kind),A
        LD      HL,dst_path
        LD      DE,item_name
        CALL    patch_metadata
        LD      A,(directory_remaining)
        OR      A
        RET     NZ
move_source:
        LD      A,(operation)
        CP      5
        RET     NZ
        LD      HL,src_path
        CALL    select_path
        LD      HL,src_file
        CALL    parse_filename
        LD      A,(transfer_item+18)
        AND     1
        JP      Z,move_source_delete
        XOR     A
        SVC     3Fh
        LD      HL,src_file
        CALL    parse_filename
move_source_delete:
        LD      A,(transfer_item)
        CP      0Fh
        SCF
        JP      Z,move_source_ready
        OR      A
move_source_ready:
        SVC     3Dh
        RET
rename_to_hl:
        PUSH    HL
        CALL    str_len
        POP     DE
        SVC     3Eh
        RET
make_temp_names:
        LD      HL,(temp_counter)
        INC     HL
        LD      (temp_counter),HL
        LD      DE,temp_name
        LD      A,'~'
        CALL    emit_char
        LD      A,'F'
        CALL    emit_char
        CALL    hex_word
        XOR     A
        CALL    emit_char
        LD      HL,temp_name
        LD      DE,backup_name
        CALL    str_copy
        LD      A,'B'
        LD      (backup_name+1),A
        LD      HL,temp_name
        LD      DE,target_name
        CALL    str_copy
        CALL    find_name
        JP      NZ,make_temp_names
        LD      HL,backup_name
        LD      DE,target_name
        CALL    str_copy
        CALL    find_name
        JP      NZ,make_temp_names
        ; Avoid choosing the user's intended name even if absent.
        LD      HL,item_name
        LD      DE,temp_name
        CALL    str_equal
        JP      Z,make_temp_names
        LD      HL,item_name
        LD      DE,backup_name
        CALL    str_equal
        JP      Z,make_temp_names
        LD      HL,item_name
        LD      DE,target_name
        CALL    str_copy
        LD      HL,temp_name
        LD      DE,item_name
        CALL    str_copy
        LD      HL,dst_path
        LD      DE,temp_file
        CALL    join_name
        LD      HL,backup_name
        LD      DE,item_name
        CALL    str_copy
        LD      HL,dst_path
        LD      DE,backup_file
        CALL    join_name
        LD      HL,target_name
        LD      DE,item_name
        JP      str_copy
str_equal:
        LD      A,(DE)
        CP      (HL)
        RET     NZ
        OR      A
        RET     Z
        INC     HL
        INC     DE
        JP      str_equal
reject_self_copy:
        LD      HL,src_file
        LD      DE,dst_file
        CALL    str_equal
        JP      Z,error_self
        LD      A,(transfer_item)
        CP      0Fh
        RET     NZ
        LD      HL,src_file
        LD      DE,dst_path
reject_self_prefix:
        LD      A,(HL)
        OR      A
        JP      Z,reject_self_boundary
        LD      B,A
        LD      A,(DE)
        CP      B
        RET     NZ
        INC     HL
        INC     DE
        JP      reject_self_prefix
reject_self_boundary:
        LD      A,(DE)
        CP      '/'
        JP      Z,error_self
        RET
delete_item:
        CALL    prepare_item
        LD      DE,src_file
        CALL    show_status
        LD      A,(transfer_item)
        CP      0Fh
        JP      NZ,delete_item_confirmed
        LD      A,(depth)
        OR      A
        JP      NZ,delete_item_confirmed
        LD      DE,msg_recursive_delete
        CALL    choose_ysx
        CP      'S'
        RET     Z
delete_item_confirmed:
        LD      A,(transfer_item+18)
        BIT     0,A
        JP      Z,delete_item_unlocked
        LD      DE,msg_unlock
        CALL    choose_ysx
        CP      'S'
        RET     Z
        LD      HL,src_file
        CALL    parse_filename
        XOR     A
        SVC     3Fh
delete_item_unlocked:
        LD      A,(transfer_item)
        CP      0Fh
        JP      NZ,delete_item_file
        CALL    walk_directory
        LD      A,(directory_remaining)
        OR      A
        RET     NZ
        ; DIR/CHDIR left IOCS inside the directory being removed.
        ; RMDIR must run with its parent current, not the target itself.
        LD      HL,src_path
        CALL    select_path
        CALL    prepare_item
        LD      HL,src_file
        CALL    parse_filename
        SCF
        SVC     3Dh
        RET
delete_item_file:
        LD      HL,src_file
        CALL    parse_filename
        OR      A
        SVC     3Dh
        RET
protect_item:
        CALL    prepare_item
        LD      A,(transfer_item+18)
        AND     0FEh
        LD      B,A
        LD      A,(protect_value)
        OR      B
        LD      (transfer_item+18),A
        LD      A,1
        LD      (meta_kind),A
        LD      HL,src_path
        LD      DE,item_name
        JP      patch_metadata
time_item:
        CALL    prepare_item
        LD      A,2
        LD      (meta_kind),A
        LD      HL,src_path
        LD      DE,item_name
        JP      patch_metadata
walk_directory:
        ; Bounded DFS. One 35-byte frame per directory, never retain
        ; an IOCS directory pointer across another directory read.
        LD      A,(depth)
        CP      10
        JP      NC,error_depth
        CALL    next_frame
        EX      DE,HL
        LD      HL,item
        LD      BC,32
        LDIR
        PUSH    DE
        LD      HL,src_path
        CALL    str_len
        POP     DE
        LD      A,B
        LD      (DE),A
        INC     DE
        PUSH    DE
        LD      HL,dst_path
        CALL    str_len
        POP     DE
        LD      A,B
        LD      (DE),A
        INC     DE
        XOR     A
        LD      (DE),A
        LD      A,(depth)
        INC     A
        LD      (depth),A
        LD      HL,item
        CALL    entry_to_name
        LD      HL,src_path
        CALL    append_directory
        LD      A,(operation)
        CP      2
        JP      Z,walk_loop
        LD      HL,dst_file
        CALL    str_len
        LD      A,B
        CP      PATHMAX-1
        JP      NC,error_path
        LD      HL,dst_file
        LD      DE,dst_path
        CALL    str_copy
        DEC     DE
        LD      A,'/'
        LD      (DE),A
        INC     DE
        XOR     A
        LD      (DE),A
walk_loop:
        CALL    check_cancel
        LD      HL,src_path
        CALL    read_directory
        ; Scan physical slots: IOCS DIR sorts and compacts entries, so
        ; an index into its result would skip the next file after DELETE.
        LD      BC,(meta_base)
        LD      HL,OPDIR
        LD      DE,2048
        CALL    raw_read
walk_scan:
        CALL    current_frame
        LD      DE,34
        ADD     HL,DE
        LD      A,(HL)
        CP      64
        JP      NC,walk_done
        INC     (HL)
        LD      DE,OPDIR
        CALL    entry_at
        CALL    is_item
        ; Empty/management slots cannot change OPDIR. Keep scanning the
        ; loaded snapshot until an operation actually changes IOCS state.
        JP      Z,walk_scan
        LD      DE,item
        LD      BC,32
        LDIR
        LD      HL,item
        CALL    entry_to_name
        LD      A,(operation)
        CP      2
        CALL    NZ,copy_item
        LD      A,(operation)
        CP      2
        CALL    Z,delete_item
        JP      walk_loop
walk_done:
        XOR     A
        LD      (directory_remaining),A
        LD      A,(operation)
        CP      1
        JP      Z,walk_restore
        LD      HL,src_path
        CALL    read_directory
        LD      HL,OPDIR
        LD      B,64
walk_check_remaining:
        CALL    is_item
        JP      Z,walk_check_next
        LD      A,1
        LD      (directory_remaining),A
        JP      walk_restore
walk_check_next:
        LD      DE,32
        ADD     HL,DE
        DJNZ    walk_check_remaining
walk_restore:
        CALL    current_frame
        LD      DE,item
        LD      BC,32
        LDIR
        LD      E,(HL)
        LD      D,0
        INC     HL
        PUSH    HL
        LD      HL,src_path
        ADD     HL,DE
        LD      (HL),0
        POP     HL
        LD      E,(HL)
        LD      HL,dst_path
        ADD     HL,DE
        LD      (HL),0
        LD      A,(depth)
        DEC     A
        LD      (depth),A
        RET
current_frame:
        LD      A,(depth)
        DEC     A
        JP      frame_address
next_frame:
        LD      A,(depth)
frame_address:
        LD      L,A
        LD      H,0
        LD      D,H
        LD      E,L
        ADD     HL,HL
        ADD     HL,HL
        ADD     HL,HL
        ADD     HL,HL
        ADD     HL,HL
        ADD     HL,DE
        ADD     HL,DE
        ADD     HL,DE
        LD      DE,tree_frames
        ADD     HL,DE
        RET
command_mkdir:
        CALL    operation_setup
        LD      DE,msg_mkdir
        CALL    input_line
        JP      C,event_loop
        CALL    validate_name
        JP      C,error_input
        LD      HL,input
        LD      DE,item_name
        CALL    str_copy
        LD      HL,src_path
        LD      DE,src_file
        CALL    join_name
        ; Use the selected pane's parent and check device readiness
        ; before asking DEVFN and MKDIR to modify the directory.
        LD      HL,src_path
        CALL    select_path
        LD      HL,src_file
        CALL    open_filename
        SVC     2Bh
        JP      operation_finish
command_rename:
        CALL    selected_entry
        JP      Z,event_loop
        CALL    operation_setup
        CALL    prepare_item
        LD      DE,msg_rename
        CALL    input_line
        JP      C,event_loop
        CALL    validate_name
        JP      C,error_input
        LD      HL,input
        LD      DE,target_name
        CALL    str_copy
        LD      HL,src_path
        CALL    read_directory
        CALL    find_name
        JP      NZ,error_collision
        LD      HL,src_file
        CALL    parse_filename
        LD      HL,input
        CALL    rename_to_hl
        JP      operation_finish
check_cancel:
        XOR     A
        CALL    read_operation_key
        RET     Z
        LD      A,B
        CP      1Bh
        JP      Z,error_cancelled
        CP      95h
        JP      Z,error_cancelled
        CP      93h
        JP      Z,error_cancelled
        RET
choose_ysx:
        CALL    show_status
choose_ysx_loop:
        LD      A,1
        CALL    read_operation_key
        LD      A,B
        CALL    upper_ascii
        CP      'Y'
        RET     Z
        CP      'S'
        RET     Z
        CP      'X'
        JP      Z,error_cancelled
        CP      1Bh
        JP      Z,error_cancelled
        CP      95h
        JP      Z,error_cancelled
        JP      choose_ysx_loop
confirm_yes:
        CALL    show_status
        LD      A,1
        CALL    read_operation_key
        LD      A,B
        CALL    upper_ascii
        CP      'Y'
        PUSH    AF
        CALL    clear_status
        POP     AF
        RET
error_memory:
        LD      DE,msg_no_buffer
        JP      operation_error
error_self:
        LD      DE,msg_self
        JP      operation_error
error_collision:
        LD      DE,msg_collision
        JP      operation_error
error_changed:
        LD      DE,msg_changed
        JP      operation_error
error_type:
        LD      DE,msg_type
        JP      operation_error
error_path:
        LD      DE,msg_bad_path
        JP      operation_error
error_input:
        LD      DE,msg_bad_input
        JP      operation_error
error_date:
        LD      DE,msg_bad_date
        JP      operation_error
error_depth:
        LD      DE,msg_depth
        JP      operation_error
error_cancelled:
        LD      DE,msg_cancel
operation_error:
        PUSH    DE
        CALL    copy_buffer_leave
        CALL    close_our_files
        POP     DE
        CALL    show_status
        LD      A,1
        CALL    read_operation_key
        JP      operation_finish
append_path:    DW 0
append_length:  DW 0
append_old:     DB 0
path_scan:      DW 0
protect_value:  DB 0
directory_remaining: DB 0

msg_no_buffer: ; Shift-JIS message, generated from messages.json
        DB 08Bh,0F3h,082h,0ABh,052h,041h,04Dh,082h,0AAh,095h,073h,091h,0ABh,082h,0B5h,082h
        DB 0C4h,082h,0A2h,082h,0DCh,082h,0B7h,081h,042h,089h,0BDh,082h,0A9h,083h,04Ch,081h
        DB 05Bh,082h,0C5h,096h,0DFh,082h,0E9h,000h
; end message: msg_no_buffer
