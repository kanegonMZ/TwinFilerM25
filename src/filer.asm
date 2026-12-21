; TwinFiler M25 / BASIC-M25 V2.0B / z80as
; Source is ASCII. Japanese file names remain Shift-JIS byte strings.
        ORG     0D000h
load_entry:
        JP      init_work
        JP      emergency_cleanup
init_work:
        PUSH    AF
        PUSH    BC
        PUSH    DE
        PUSH    HL
        XOR     A
        LD      HL,work_area
        LD      (HL),A
        LD      DE,work_area+1
        LD      BC,data_end-work_area-1
        LDIR
        ; Reentry keeps the existing pending-file state and paths.
        LD      HL,start
        LD      (load_entry+1),HL
        POP     HL
        POP     DE
        POP     BC
        POP     AF
        JP      start

SVC     MACRO
        RST     18h
        DB      %1
        ENDM

DIRBUF  EQU     1000h
MLMD    EQU     0800h
WORKBASE EQU    0A000h
DATA    EQU     08000h
LEFTDIR EQU     WORKBASE
RIGHTDIR EQU    WORKBASE+0800h
OPDIR   EQU     WORKBASE+1000h
SECTOR  EQU     WORKBASE+1800h
COPYBUF EQU     8192
input   EQU     WORKBASE+1900h
PATHMAX EQU     190
ROWS    EQU     20
KEYARGO EQU     98h
; Panel layout: path[192], marks[64], count,cursor,top,freeK[2].
PCOUNT  EQU     256
PCURSOR EQU     257
PTOP    EQU     258
PFREE   EQU     259
PERROR  EQU     261

start:
        PUSH    AF
        PUSH    BC
        PUSH    DE
        PUSH    HL
        PUSH    IX
        PUSH    IY
        LD      (basic_sp),SP
        LD      A,(0572h)
        LD      (basic_tron_map),A
        ; Keep BASIC's common-RAM stack; banked work buffers must not own SP.
        LD      HL,0578h
        LD      DE,saved_map
        LD      BC,8
        LDIR
        LD      HL,0580h
        LD      DE,0578h
        LD      BC,8
        LDIR
        LD      A,1
        LD      (running),A
        XOR     A
        LD      (screen_owned),A
        LD      (active),A
        LD      (help_visible),A
        LD      (status_transient),A
        LD      (exit_commit),A
        LD      (exit_name),A
        LD      (original_path),A
        LD      HL,panel_left
        LD      BC,data_end-panel_left
        CALL    zero_mem
        LD      (ui_sp),SP
        CALL    io_install
        CALL    work_buffer_acquire
        JP      C,quit
        CALL    screen_capture
        JP      C,quit
        CALL    screen_init
        CALL    initial_paths
        CALL    refresh_both
        CALL    update_screen
        LD      DE,version_message
        CALL    show_transient_status
event_loop:
        LD      (ui_sp),SP
        LD      (io_sp),SP
        LD      HL,io_operation_error
        LD      (io_resume),HL
        LD      A,(status_transient)
        CP      2
        CALL    Z,clear_status
        CALL    update_screen
        LD      A,1
        LD      HL,argo_mode
        BIT     0,(HL)
        JR      NZ,event_read_key
        OR      8               ; Let IOCS handle the ARGO key in CALL mode.
event_read_key:
        SVC     0Dh
        LD      A,(help_visible)
        LD      HL,status_transient
        OR      (HL)
        OR      A
        JR      Z,dispatch_key
        PUSH    BC
        CALL    clear_status
        POP     BC

dispatch_key:
        LD      A,B
        BIT     7,C
        JP      NZ,special_key
        CP      1Bh
        JP      Z,command_escape
        CP      1Ch
        JP      Z,key_right
        CP      1Dh
        JP      Z,key_left
        CP      1Eh
        JP      Z,key_up
        CP      1Fh
        JP      Z,key_down
        CP      11h
        JP      Z,key_down
        CP      12h
        JP      Z,key_up
        CP      13h
        JP      Z,key_right
        CP      14h
        JP      Z,key_left
        CP      0Dh
        JP      Z,key_enter
        CP      08h
        JP      Z,key_parent
        CP      20h
        JP      Z,key_mark
        CALL    upper_ascii
        CP      'Q'
        JP      Z,command_quit
        CP      'V'
        JP      Z,command_graphics
        CP      'I'
        JP      Z,command_info
        CP      'L'
        JP      Z,key_path
        CP      'H'
        JP      Z,command_help
        CP      'M'
        JP      Z,command_move
        CP      'C'
        JP      Z,command_copy
        CP      'D'
        JP      Z,command_delete
        CP      'K'
        JP      Z,command_mkdir
        CP      'R'
        JP      Z,command_rename
        CP      'A'
        JP      Z,command_protect
        CP      'T'
        JP      Z,command_time
        CP      'U'
        JP      Z,command_unmark
        CP      'F'
        CALL    Z,refresh_both
        JP      event_loop
special_key:
        CP      KEYARGO
        JR      Z,special_argo
        CP      95h
        JR      Z,command_escape
        CP      8Dh
        JP      Z,key_page_up
        CP      8Eh
        JP      Z,key_page_up
        CP      8Fh
        JP      Z,key_page_down
        JP      event_loop
special_argo:
        LD      A,(argo_mode)
        OR      A
        JP      Z,event_loop
        LD      HL,0ED0h
        RES     6,(HL)          ; Consume IOCS's pending ARGO request.
        LD      HL,06A2h
        RES     7,(HL)
        LD      C,0             ; Treat ARGO as plain Q, even with SHIFT held.
        JR      command_quit
read_operation_key:
        SVC     0Dh
        RET     Z
        PUSH    AF
        LD      A,(argo_mode)
        OR      A
        JR      Z,operation_key_return
        BIT     7,C
        JR      Z,operation_key_return
        LD      A,B
        CP      KEYARGO
        JP      Z,special_argo
operation_key_return:
        POP     AF
        RET
command_escape:
        PUSH    BC
        CALL    selected_entry
        POP     BC
        JR      Z,escape_quit
        LD      A,(item)
        CP      0Fh
        JR      Z,escape_quit
        LD      DE,exit_name
        BIT     2,C
        JR      NZ,escape_basename
        CALL    get_panel
        LD      DE,exit_name
        CALL    join_name
        JR      escape_quit
escape_basename:
        LD      HL,item_name
        CALL    str_copy
escape_quit:
        LD      C,0
command_quit:
        PUSH    BC
        CALL    io_close_pending
        POP     BC
        LD      (io_sp),SP
        LD      HL,quit_finish
        LD      (io_resume),HL
        BIT     2,C             ; INKEY modifier bit 2 is physical SHIFT.
        JR      NZ,quit_change_path
        LD      A,(argo_mode)
        OR      A
        JR      NZ,quit_finish  ; ARGO restores the caller's device state.
        LD      HL,original_path
        LD      A,(HL)
        OR      A
        CALL    NZ,select_path
        JR      quit_finish
quit_change_path:
        LD      A,(argo_mode)
        OR      A
        CALL    NZ,restore_device_state
        CALL    work_buffer_map
        CALL    get_panel
        CALL    select_path
        LD      A,(0842h)
        LD      (exit_drive),A
        LD      A,1
        LD      (exit_commit),A
        JR      quit_finish
restore_device_state:
        DI
        LD      A,DATA/8192
        OUT     (0B4h),A
        LD      A,(argo_context_block)
        OUT     (0B5h),A
        LD      HL,DATA+1000h
        LD      DE,02000h
        LD      BC,01000h
        LDIR
        EI
        RET
argo_context_block: DB 0
quit:
        ; A failed allocation must not use scratch RAM in BASIC's bank.
        LD      A,(work_buffer_owned)
        OR      A
        CALL    NZ,io_close_pending
quit_finish:
        CALL    emergency_cleanup
        LD      A,(argo_mode)
        OR      A
        CALL    Z,print_exit_name
        LD      SP,(basic_sp)
        POP     IY
        POP     IX
        POP     HL
        POP     DE
        POP     BC
        POP     AF
        RET
print_exit_name:
        LD      DE,exit_name
        LD      A,(exit_name)
        OR      A
        RET     Z
        SVC     65h
        LD      A,0Dh
        SVC     03h
        XOR     A
        LD      (exit_name),A
        RET
; BASIC's ON ERROR calls D003h on an IOCS non-local error exit.
; It must return on its CURRENT stack, never on the old CALL's stack.
emergency_cleanup:
        LD      A,(running)
        OR      A
        RET     Z
        CALL    copy_buffer_release
        CALL    full_window
        CALL    screen_restore
        CALL    work_buffer_release
        CALL    io_uninstall
        XOR     A
        LD      (running),A
        LD      (screen_owned),A
        LD      HL,saved_map
        LD      DE,0578h
        LD      BC,8
        LDIR
        RET
screen_owned: DB 0
argo_mode: DB 0
exit_commit: DB 0
exit_drive: DB 0

; All strings used by IOCS live above 8000h. Never use IX/IY as
; persistent caller state across an SVC: IOCS may destroy them.
str_len:
        LD      B,0
str_len_loop:
        LD      A,(HL)
        OR      A
        RET     Z
        INC     HL
        INC     B
        JP      str_len_loop
str_copy:
        LD      A,(HL)
        LD      (DE),A
        INC     HL
        INC     DE
        OR      A
        JP      NZ,str_copy
        RET
zero_mem:
        LD      (HL),0
        DEC     BC
        LD      D,H
        LD      E,L
        INC     DE
        LDIR
        RET
upper_ascii:
        CP      'a'
        RET     C
        CP      'z'+1
        RET     NC
        SUB     20h
        RET
get_panel:
        LD      HL,panel_left
        LD      DE,LEFTDIR
        LD      A,(active)
        OR      A
        RET     Z
        LD      HL,panel_right
        LD      DE,RIGHTDIR
        RET
entry_at:
        ; DE=directory, A=index -> HL=entry
        LD      L,A
        LD      H,0
        ADD     HL,HL
        ADD     HL,HL
        ADD     HL,HL
        ADD     HL,HL
        ADD     HL,HL
        ADD     HL,DE
        RET
is_item:
        ; HL=32-byte directory entry. Z=not an operable user entry.
        LD      A,(HL)
        OR      A
        RET     Z
        CP      10h
        JP      NC,is_item_no
        PUSH    HL
        INC     HL
        LD      A,(HL)
        CP      '.'
        JP      NZ,is_item_yes
        INC     HL
        LD      A,(HL)
        CP      0Dh
        JP      Z,is_item_pop_no
        CP      '.'
        JP      NZ,is_item_yes
        INC     HL
        LD      A,(HL)
        CP      0Dh
        JP      Z,is_item_pop_no
is_item_yes:
        POP     HL
        LD      A,1
        OR      A
        RET
is_item_pop_no:
        POP     HL
is_item_no:
        XOR     A
        RET
entry_to_name:
        ; HL=entry; copy name to item_name, NUL instead of CR.
        INC     HL
        LD      DE,item_name
        LD      B,16
entry_name_loop:
        LD      A,(HL)
        CP      0Dh
        JP      Z,entry_name_end
        LD      (DE),A
        INC     HL
        INC     DE
        DJNZ    entry_name_loop
entry_name_end:
        XOR     A
        LD      (DE),A
        RET
join_name:
        ; HL=directory path, DE=output. append item_name.
        CALL    str_copy
        DEC     DE
        LD      HL,item_name
        JP      str_copy
selected_entry:
        CALL    get_panel
        PUSH    DE
        LD      BC,PCOUNT
        ADD     HL,BC
        LD      A,(HL)
        OR      A
        POP     DE
        RET     Z
        INC     HL
        LD      A,(HL)
        CALL    entry_at
        CALL    is_item
        RET     Z
        LD      DE,item
        LD      BC,32
        LDIR
        LD      HL,item
        CALL    entry_to_name
        LD      A,1
        OR      A
        RET
operation_setup:
        LD      A,(source_open)
        LD      HL,target_open
        OR      (HL)
        CALL    NZ,io_close_pending
        LD      A,(source_open)
        LD      HL,target_open
        OR      (HL)
        JP      NZ,io_pending_error
        XOR     A
        LD      (depth),A
        CALL    get_panel
        LD      DE,src_path
        CALL    str_copy
        LD      A,(active)
        XOR     1
        LD      HL,panel_left
        OR      A
        JP      Z,operation_setup_dst
        LD      HL,panel_right
operation_setup_dst:
        LD      DE,dst_path
        JP      str_copy

        INCLUDE "src/dates.asm"
        INCLUDE "src/errors.asm"
        INCLUDE "src/files.asm"
        INCLUDE "src/operations.asm"
        INCLUDE "src/screen.asm"
        INCLUDE "src/snapshot.asm"
        INCLUDE "src/graphics.asm"
code_end:
        OFFSET  code_end
work_area:
basic_sp:       DW 0
ui_sp:          DW 0
saved_map:      DS 8
running:        DB 0
active:         DB 0
depth:          DB 0
batch_index:    DB 0
batch_marked:   DB 0
operation:      DB 0
temp_counter:   DW 0
old_present:    DB 0
old_locked:     DB 0
copy_sector:    DW 0
copy_left:      DW 0
copy_offset:    DW 0
copy_size:      DW 0
dst_sector:     DW 0
meta_base:      DW 0
meta_lba:       DW 0
meta_kind:      DB 0
meta_path:      DW 0
meta_entry:     DW 0
scan_index:     DB 0
refresh_panel:  DW 0
refresh_dir:    DW 0
display_panel:  DW 0
display_dir:    DW 0
display_x:      DB 0
display_y:      DB 0
display_index:  DB 0
format_mode:    DB 0
year:          DB 0
month:         DB 0
day:           DB 0
hour:          DB 0
minute:        DB 0
; Keep pending CLOSE paths resident across release and later reentry.
src_path:      DS 192
dst_path:      DS 192
original_path: DS 192
exit_name:    DS 208
panel_left:    DS PERROR+1
panel_right:   DS PERROR+1
data_end:
        OFFSET  WORKBASE+1A00h
date_digits:   DS 10
packed_date:   DS 4
item:          DS 32
transfer_item: DS 32
old_item:      DS 32
src_file:      DS 208
dst_file:      DS 208
temp_file:     DS 208
backup_file:   DS 208
item_name:     DS 17
target_name:   DS 17
temp_name:     DS 17
backup_name:   DS 17
copy_name:     DS 17
line_buffer:   DS 81
date_text:     DS 15
number_buffer: DS 12
tree_frames:   DS 350
work_buffer_end:
        END     ; work offsets (no bytes in the load file)
        IF data_end > 10000h
        ERROR "Resident work area exceeds address space"
        ENDIF
        END     0D000h
