; IOCS adapter. Ordinary file allocation/deletion is left to BASIC's IOCS.
; Only metadata uses the documented abstract sector driver (not FDC/SASI I/O).
select_path:
        ; HL = absolute directory path, ending '/'.
        LD      (work_path),HL
        LD      D,H
        LD      E,L
        LD      B,0
select_device_len:
        LD      A,(HL)
        INC     HL
        INC     B
        CP      ':'
        JP      NZ,select_device_len
        LD      A,1
        SVC     7Bh
        SVC     3Ah
        ; Detect an unavailable device via the driver's Carry result
        ; before DIR/path helpers can enter BASIC's device-error UI.
        LD      HL,SECTOR
        LD      BC,15
        LD      DE,256
        CALL    raw_read
        LD      HL,(work_path)
        PUSH    HL
        CALL    str_len
        POP     DE
        SVC     2Ch
        SVC     3Ah
        RET
parse_filename:
        ; File operations consume MLMD's selected entry. DEVNM alone
        ; leaves the containing directory there; DEVFN loads the file.
        PUSH    HL
        CALL    str_len
        POP     DE
        SVC     2Dh
        RET
open_filename:
        PUSH    HL
        CALL    str_len
        POP     DE
        SVC     2Dh
        RET
read_directory:
        CALL    select_path
        XOR     A
        LD      B,0
        LD      DE,empty
        SVC     39h
        LD      HL,DIRBUF
        LD      DE,OPDIR
        LD      BC,2048
        LDIR
        LD      HL,0010h
        LD      (meta_base),HL
        LD      HL,OPDIR
        LD      B,64
directory_base_loop:
        LD      A,(HL)
        CP      0Fh
        JP      NZ,directory_base_next
        PUSH    HL
        INC     HL
        LD      A,(HL)
        CP      '.'
        JP      NZ,directory_base_pop
        INC     HL
        LD      A,(HL)
        CP      0Dh
        JP      NZ,directory_base_pop
        LD      DE,28
        ADD     HL,DE
        LD      E,(HL)
        INC     HL
        LD      D,(HL)
        LD      (meta_base),DE
directory_base_pop:
        POP     HL
directory_base_next:
        LD      DE,32
        ADD     HL,DE
        DJNZ    directory_base_loop
        RET
raw_read:
        LD      IX,(085Bh)
        JP      raw_transfer
raw_write:
        LD      IX,(085Dh)
raw_transfer:
        ; Buffers stay outside IOCS's 2000h-7FFFh window. DATA uses
        ; the chosen page and its matching entry in the transfer map.
        LD      A,(0846h)
        SVC     7Ch
        JP      C,io_error
        RET
find_name:
        ; OPDIR holds a directory, target_name is NUL terminated.
        ; NZ=found (HL=entry), Z=not found. Do not match mode 00/80/81.
        LD      HL,OPDIR
        LD      B,64
find_name_loop:
        LD      A,(HL)
        OR      A
        JP      Z,find_name_next
        CP      10h
        JP      NC,find_name_next
        PUSH    HL
        PUSH    BC
        INC     HL
        LD      DE,target_name
        LD      B,17
find_name_compare:
        LD      A,(DE)
        OR      A
        JP      Z,find_name_terminator
        CP      (HL)
        JP      NZ,find_name_miss
        INC     HL
        INC     DE
        DJNZ    find_name_compare
        JP      find_name_miss
find_name_terminator:
        LD      A,(HL)
        CP      0Dh
        JP      NZ,find_name_miss
        POP     BC
        POP     HL
        LD      A,1
        OR      A
        RET
find_name_miss:
        POP     BC
        POP     HL
find_name_next:
        LD      DE,32
        ADD     HL,DE
        DJNZ    find_name_loop
        XOR     A
        RET
locate_metadata:
        ; HL=parent directory, DE=name. Read original on-disk order,
        ; not IOCS's sorted directory. Preserve all neighbouring bytes.
        LD      (meta_path),HL
        EX      DE,HL
        LD      DE,target_name
        CALL    str_copy
        LD      HL,(meta_path)
        CALL    read_directory
        LD      BC,(meta_base)
        LD      HL,OPDIR
        LD      DE,2048
        CALL    raw_read
        CALL    find_name
        JP      Z,error_changed
        LD      (meta_entry),HL
        LD      A,H
        SUB     OPDIR/256
        LD      E,A
        LD      D,0
        LD      HL,(meta_base)
        ADD     HL,DE
        LD      (meta_lba),HL
        LD      HL,(meta_entry)
        RET
patch_metadata:
        ; meta_kind 0=copy info, 1=protect, 2=date.
        ; HL=parent path, DE=name. transfer_item supplies source info.
        CALL    locate_metadata
        LD      A,(transfer_item)
        CP      (HL)
        JP      NZ,error_changed
        LD      A,(HL)
        LD      (patch_type),A
        PUSH    HL
        LD      DE,30
        ADD     HL,DE
        LD      E,(HL)
        INC     HL
        LD      D,(HL)
        LD      (patch_child),DE
        POP     HL
        CALL    patch_entry
        LD      HL,(meta_entry)
        LD      L,0
        LD      BC,(meta_lba)
        LD      DE,256
        CALL    raw_write
        ; A directory's '.' entry describes the same directory.
        LD      A,(patch_type)
        CP      0Fh
        RET     NZ
        LD      BC,(patch_child)
        LD      HL,SECTOR
        LD      DE,256
        CALL    raw_read
        LD      HL,SECTOR
        LD      B,8
patch_self_scan:
        PUSH    BC
        PUSH    HL
        LD      A,(HL)
        CP      0Fh
        JP      NZ,patch_self_next
        INC     HL
        LD      A,(HL)
        CP      '.'
        JP      NZ,patch_self_next
        INC     HL
        LD      A,(HL)
        CP      0Dh
        JP      Z,patch_self_found
patch_self_next:
        POP     HL
        LD      DE,32
        ADD     HL,DE
        POP     BC
        DJNZ    patch_self_scan
        JP      error_changed
patch_self_found:
        POP     HL
        POP     BC
        CALL    patch_entry
        LD      HL,SECTOR
        LD      BC,(patch_child)
        LD      DE,256
        JP      raw_write
patch_entry:
        ; Copy mode preserves the source entry through byte29. Keep the
        ; destination's allocation reference at30..31. A renamed file or
        ; a directory's '.' retains its own filename field.
        LD      (patch_ptr),HL
        LD      A,(meta_kind)
        OR      A
        JP      Z,patch_entry_copy
        CP      2
        JP      Z,patch_entry_date
        ; Explicit protection editing changes only the WP bit.
        LD      DE,18
        ADD     HL,DE
        LD      A,(transfer_item+18)
        AND     1
        LD      B,A
        LD      A,(HL)
        AND     0FEh
        OR      B
        LD      (HL),A
        RET
patch_entry_copy:
        PUSH    HL
        INC     HL
        LD      DE,transfer_item+1
        LD      B,17
patch_copy_name:
        LD      A,(DE)
        CP      (HL)
        JR      NZ,patch_copy_keep_name
        CP      0Dh
        JR      Z,patch_copy_whole
        INC     HL
        INC     DE
        DJNZ    patch_copy_name
patch_copy_whole:
        POP     DE
        LD      HL,transfer_item
        LD      BC,30
        LDIR
        RET
patch_copy_keep_name:
        POP     HL
        LD      DE,18
        ADD     HL,DE
        EX      DE,HL
        LD      HL,transfer_item+18
        LD      BC,12
        LDIR
        RET
patch_entry_date:
        LD      HL,(patch_ptr)
        LD      DE,26
        ADD     HL,DE
        EX      DE,HL
        LD      HL,transfer_item+26
        LD      A,(meta_kind)
        CP      2
        JP      NZ,patch_date_copy
        LD      HL,packed_date
patch_date_copy:
        LD      BC,4
        LDIR
        RET

copy_file_data:
        CALL    copy_buffer_reserve
copy_file_dispatch:
        ; transfer_item=source entry. src_path/src_file, temp_file set.
        LD      A,(transfer_item)
        CP      1
        JP      Z,copy_contiguous
        CP      2
        JP      Z,copy_contiguous
        CP      3
        JP      Z,copy_sequential
        CP      4
        JP      Z,copy_random
        JP      error_type
copy_contiguous:
        LD      HL,src_path
        CALL    select_path
        LD      HL,src_file
        CALL    open_filename
        SVC     2Fh
        LD      HL,(MLMD+30)
        LD      (copy_sector),HL
        LD      HL,(transfer_item+20)
        LD      (copy_left),HL
        LD      HL,dst_path
        CALL    select_path
        LD      HL,temp_file
        CALL    open_filename
        LD      HL,transfer_item
        LD      DE,MLMD
        ; Keep the temp filename filled by DEVFN, copy only metadata.
        LD      A,(HL)
        LD      (MLMD),A
        LD      HL,transfer_item+20
        LD      DE,MLMD+20
        LD      BC,6
        LDIR
        XOR     A
        LD      (MLMD+18),A
        SVC     31h
        LD      HL,(MLMD+30)
        LD      (dst_sector),HL
copy_contiguous_loop:
        LD      HL,(copy_left)
        LD      A,H
        OR      L
        RET     Z
        LD      DE,COPYBUF
        OR      A
        SBC     HL,DE
        JP      NC,copy_contiguous_size
        LD      DE,(copy_left)
copy_contiguous_size:
        LD      (copy_size),DE
        LD      HL,src_path
        CALL    select_path
        CALL    copy_buffer_map
        LD      HL,DATA
        LD      DE,(copy_size)
        LD      BC,(copy_sector)
        LD      A,1
        SVC     42h
        CALL    copy_buffer_leave
        LD      HL,dst_path
        CALL    select_path
        CALL    copy_buffer_map
        LD      HL,DATA
        LD      DE,(copy_size)
        LD      BC,(dst_sector)
        LD      A,2
        SVC     42h
        CALL    copy_buffer_leave
        LD      HL,(copy_left)
        LD      DE,(copy_size)
        OR      A
        SBC     HL,DE
        LD      (copy_left),HL
        ; Only a final transfer can be less than COPYBUF bytes.
        LD      HL,(copy_sector)
        LD      DE,COPYBUF/256
        ADD     HL,DE
        LD      (copy_sector),HL
        LD      HL,(dst_sector)
        ADD     HL,DE
        LD      (dst_sector),HL
        CALL    check_cancel
        JP      copy_contiguous_loop
copy_sequential:
        ; BSD records hold 254 data bytes and a two-byte next sector.
        ; Read the chain directly. IOCS still allocates, writes and closes
        ; the output, with PRSTR batching up to 254 binary bytes per call.
        LD      HL,src_path
        CALL    select_path
        LD      HL,src_file
        CALL    open_filename
        SVC     2Fh
        LD      A,(MLMD)
        CP      3
        JP      NZ,error_changed
        LD      HL,(MLMD+30)
        LD      (copy_sector),HL
        LD      HL,(MLMD+20)
        LD      DE,(transfer_item+20)
        OR      A
        SBC     HL,DE
        JP      NZ,error_changed
        EX      DE,HL
        LD      (copy_left),HL
        LD      HL,dst_path
        CALL    select_path
        LD      HL,temp_file
        CALL    open_filename
        LD      A,3
        LD      (MLMD),A
        XOR     A
        LD      (MLMD+18),A
        LD      A,81h
        LD      D,2
        SVC     33h
        LD      A,1
        LD      (target_open),A
copy_sequential_block:
        LD      HL,(copy_left)
        LD      A,H
        OR      L
        JP      Z,copy_sequential_close
        LD      HL,src_path
        CALL    select_path
        CALL    copy_buffer_map
        LD      HL,DATA
        LD      (copy_pointer),HL
copy_sequential_read:
        LD      BC,(copy_sector)
        LD      A,B
        OR      C
        JP      Z,error_changed
        LD      DE,256
        CALL    raw_read
        LD      HL,(copy_pointer)
        LD      DE,254
        ADD     HL,DE
        LD      E,(HL)
        INC     HL
        LD      D,(HL)
        DEC     HL
        LD      (copy_sector),DE
        LD      (copy_pointer),HL
        LD      DE,DATA+31*254
        OR      A
        SBC     HL,DE
        JR      Z,copy_sequential_write_setup
        LD      HL,(copy_left)
        LD      DE,254
        OR      A
        SBC     HL,DE
        JR      C,copy_sequential_write_setup
        JR      Z,copy_sequential_write_setup
        LD      (copy_left),HL
        LD      HL,(copy_pointer)
        JR      copy_sequential_read
copy_sequential_write_setup:
        ; copy_left still includes the last sector of this batch.
        LD      HL,(copy_left)
        LD      DE,254
        OR      A
        SBC     HL,DE
        LD      BC,254
        JR      NC,copy_sequential_count
        LD      BC,(copy_left)
        LD      HL,0
copy_sequential_count:
        LD      (copy_left),HL
        LD      A,C
        LD      (copy_last),A
        LD      A,81h
        SVC     2Eh
        LD      DE,DATA
copy_sequential_write:
        LD      HL,(copy_pointer)
        LD      BC,-254
        ADD     HL,BC
        OR      A
        SBC     HL,DE
        LD      B,254
        JR      NZ,copy_sequential_emit
        LD      A,(copy_last)
        LD      B,A
copy_sequential_emit:
        SVC     37h
        LD      HL,254
        ADD     HL,DE
        EX      DE,HL
        LD      HL,(copy_pointer)
        OR      A
        SBC     HL,DE
        JR      NZ,copy_sequential_write
        CALL    copy_buffer_leave
        CALL    check_cancel
        JP      copy_sequential_block
copy_sequential_close:
        LD      HL,dst_path
        CALL    select_path
        LD      A,81h
        LD      B,0FFh
        SVC     38h
        XOR     A
        LD      (target_open),A
        RET
copy_random:
        LD      HL,src_path
        CALL    select_path
        LD      HL,src_file
        CALL    open_filename
        LD      A,80h
        LD      DE,0407h
        SVC     33h
        LD      A,1
        LD      (source_open),A
        LD      HL,dst_path
        CALL    select_path
        LD      HL,temp_file
        CALL    open_filename
        LD      A,4
        LD      (MLMD),A
        XOR     A
        LD      (MLMD+18),A
        LD      A,81h
        LD      DE,0407h
        SVC     33h
        LD      A,1
        LD      (target_open),A
        ; BRD's entry length is measured in 32-byte units. Transfer
        ; 256-byte sectors then restore its exact original length.
        LD      HL,(transfer_item+20)
        LD      DE,7
        ADD     HL,DE
        JP      C,error_type
        SRL     H
        RR      L
        SRL     H
        RR      L
        SRL     H
        RR      L
        LD      (copy_left),HL
        LD      HL,0
        LD      (copy_offset),HL
copy_random_loop:
        LD      HL,(copy_left)
        LD      A,H
        OR      L
        JP      Z,copy_random_done
        LD      DE,COPYBUF/256
        OR      A
        SBC     HL,DE
        JP      C,copy_random_last
        JP      NZ,copy_random_size
copy_random_last:
        LD      DE,(copy_left)
        LD      A,(transfer_item+20)
        AND     7
        JP      Z,copy_random_size
        DEC     DE
        LD      A,D
        OR      E
        JP      NZ,copy_random_size
        ; Only the final partial sector bypasses BRD's logical EOF.
        LD      HL,256
        LD      (copy_size),HL
        CALL    copy_random_tail
        JP      copy_random_output
copy_random_size:
        LD      H,E
        LD      L,0
        LD      (copy_size),HL
        LD      A,80h
        SVC     2Eh
        CALL    copy_buffer_map
        LD      HL,DATA
        LD      BC,(copy_offset)
        LD      DE,(copy_size)
        LD      A,5
        SVC     40h
copy_random_output:
        LD      A,81h
        SVC     2Eh
        LD      HL,DATA
        LD      BC,(copy_offset)
        LD      DE,(copy_size)
        LD      A,6
        SVC     40h
        CALL    copy_buffer_leave
        LD      A,(copy_size+1)
        LD      E,A
        LD      D,0
        LD      HL,(copy_offset)
        ADD     HL,DE
        LD      (copy_offset),HL
        LD      HL,(copy_left)
        OR      A
        SBC     HL,DE
        LD      (copy_left),HL
        CALL    check_cancel
        JP      copy_random_loop
copy_random_tail:
        LD      HL,src_path
        CALL    select_path
        LD      HL,(copy_offset)
        LD      B,4
copy_random_index:
        SRL     H
        RR      L
        DJNZ    copy_random_index
        ADD     HL,HL
        LD      A,L
        LD      (random_index),A
        LD      E,H
        LD      D,0
        LD      HL,(transfer_item+30)
        ADD     HL,DE
        LD      B,H
        LD      C,L
        LD      HL,SECTOR
        LD      DE,256
        CALL    raw_read
        LD      A,(random_index)
        LD      L,A
        LD      H,SECTOR/256
        LD      E,(HL)
        INC     HL
        LD      D,(HL)
        LD      A,D
        OR      E
        JP      Z,error_changed
        LD      A,(copy_offset)
        AND     15
        LD      L,A
        LD      H,0
        ADD     HL,DE
        LD      B,H
        LD      C,L
        CALL    copy_buffer_map
        LD      HL,DATA
        LD      DE,256
        JP      raw_read
random_index: DB 0
copy_random_done:
        LD      A,80h
        LD      B,0FFh
        SVC     38h
        XOR     A
        LD      (source_open),A
        ; CLKL finalizes BRD in the current directory. The tail read
        ; selected the source path, and closing the source also changes
        ; IOCS state. Restore the destination before committing it.
        LD      HL,dst_path
        CALL    select_path
        LD      A,81h
        LD      B,0FFh
        SVC     38h
        XOR     A
        LD      (target_open),A
        RET
close_our_files:
        LD      A,(target_open)
        OR      A
        JP      Z,close_our_source
        XOR     A
        LD      (target_open),A
        LD      A,81h
        LD      B,0
        SVC     38h
close_our_source:
        LD      A,(source_open)
        OR      A
        RET     Z
        XOR     A
        LD      (source_open),A
        LD      A,80h
        LD      B,0FFh
        SVC     38h
        RET
source_open:    DB 0
target_open:    DB 0
copy_last:      DB 0
copy_pointer:   DW 0
work_path:      DW 0
patch_type:     DB 0
patch_child:    DW 0
patch_ptr:      DW 0
