; Date wire format: Super MZ Katsuyo Kenkyu pp.257-258.
; Input text YYMMDDHHMM. Each digit validated, then calendar checked.
parse_date:
        LD      HL,input
        LD      DE,date_digits
        LD      B,10
parse_date_digit:
        LD      A,(HL)
        SUB     '0'
        CP      10
        JP      NC,date_invalid
        LD      (DE),A
        INC     HL
        INC     DE
        DJNZ    parse_date_digit
        LD      A,(HL)
        OR      A
        JP      NZ,date_invalid
        LD      HL,date_digits
        CALL    two_digits
        LD      (year),A
        CALL    two_digits
        LD      (month),A
        OR      A
        JP      Z,date_invalid
        CP      13
        JP      NC,date_invalid
        CALL    two_digits
        LD      (day),A
        OR      A
        JP      Z,date_invalid
        CALL    two_digits
        LD      (hour),A
        CP      24
        JP      NC,date_invalid
        CALL    two_digits
        LD      (minute),A
        CP      60
        JP      NC,date_invalid
        LD      A,(month)
        DEC     A
        LD      E,A
        LD      D,0
        LD      HL,month_days
        ADD     HL,DE
        LD      B,(HL)
        LD      A,(month)
        CP      2
        JP      NZ,date_check_day
        LD      A,(year)
        AND     3
        JP      NZ,date_check_day
        INC     B
date_check_day:
        LD      A,(day)
        DEC     A
        CP      B
        JP      NC,date_invalid
        LD      HL,date_digits
        LD      A,(HL)
        RLCA
        RLCA
        RLCA
        RLCA
        INC     HL
        OR      (HL)
        LD      (packed_date),A
        ; month five bits, day tens two bits, day ones bit3.
        INC     HL
        LD      A,(HL)
        RRCA
        LD      B,A
        INC     HL
        LD      A,(HL)
        RLCA
        RLCA
        RLCA
        OR      B
        LD      B,A
        INC     HL
        LD      A,(HL)
        ADD     A,A
        OR      B
        LD      B,A
        INC     HL
        LD      A,(HL)
        RRCA
        RRCA
        RRCA
        AND     1
        OR      B
        LD      (packed_date+1),A
        LD      A,(HL)
        AND     7
        RRCA
        RRCA
        RRCA
        LD      B,A
        INC     HL
        LD      A,(HL)
        RLCA
        RLCA
        RLCA
        OR      B
        LD      B,A
        INC     HL
        LD      A,(HL)
        SRL     A
        OR      B
        LD      (packed_date+2),A
        LD      A,(HL)
        AND     1
        RRCA
        LD      B,A
        INC     HL
        LD      A,(HL)
        RLCA
        RLCA
        RLCA
        RLCA
        OR      B
        LD      B,A
        INC     HL
        LD      A,(HL)
        OR      B
        LD      (packed_date+3),A
        OR      A
        RET
date_invalid:
        SCF
        RET
two_digits:
        LD      A,(HL)
        ADD     A,A
        LD      C,A
        ADD     A,A
        ADD     A,A
        ADD     A,C
        INC     HL
        ADD     A,(HL)
        INC     HL
        RET
format_date:
        ; HL=packed date -> date_text YY/MM/DD HH:MM, NUL.
        LD      DE,date_text
        LD      A,(HL)
        RRCA
        RRCA
        RRCA
        RRCA
        AND     15
        CALL    emit_digit
        LD      A,(HL)
        AND     15
        CALL    emit_digit
        LD      A,'/'
        CALL    emit_char
        INC     HL
        LD      A,(HL)
        RLCA
        AND     1
        CALL    emit_digit
        LD      A,(HL)
        RRCA
        RRCA
        RRCA
        AND     15
        CALL    emit_digit
        LD      A,'/'
        CALL    emit_char
        LD      A,(HL)
        SRL     A
        AND     3
        CALL    emit_digit
        LD      A,(HL)
        AND     1
        RLCA
        RLCA
        RLCA
        LD      B,A
        INC     HL
        LD      A,(HL)
        RLCA
        RLCA
        RLCA
        AND     7
        OR      B
        CALL    emit_digit
        LD      A,' '
        CALL    emit_char
        LD      A,(HL)
        RRCA
        RRCA
        RRCA
        AND     3
        CALL    emit_digit
        LD      A,(HL)
        AND     7
        ADD     A,A
        LD      B,A
        INC     HL
        LD      A,(HL)
        RLCA
        AND     1
        OR      B
        CALL    emit_digit
        LD      A,':'
        CALL    emit_char
        LD      A,(HL)
        RRCA
        RRCA
        RRCA
        RRCA
        AND     7
        CALL    emit_digit
        LD      A,(HL)
        AND     15
        CALL    emit_digit
        XOR     A
emit_char:
        LD      (DE),A
        INC     DE
        RET
emit_digit:
        ADD     A,'0'
        JP      emit_char
month_days:
        DB      31,28,31,30,31,30,31,31,30,31,30,31
