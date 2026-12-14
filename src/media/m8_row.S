/* Exactly one 4176-byte row. Both ends are at least 16-byte aligned.
 * Packed odd rows may differ from the camera stride by 16 mod 32.
 * Keep all transfers wide even for that residue. No row-tail overrun. */
.syntax unified
.thumb
.text
.balign 4
.global m8_row
.type m8_row,%function
.thumb_func
m8_row:
    push.w {r4-r10,lr}
    movs r2,#130
1:  ldmia.w r1!,{r3-r10}
    stmia.w r0!,{r3-r10}
    subs r2,#1
    bne 1b
    ldmia.w r1!,{r3-r6}
    stmia.w r0!,{r3-r6}
    pop.w {r4-r10,pc}
.size m8_row,.-m8_row
