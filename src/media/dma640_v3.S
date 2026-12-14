.syntax unified
.thumb
.text
.balign 4
/* r0=dst, r1=src, r2=byte count. Disjoint ranges. Use byte copies
 * for mismatched alignments, equal-residue prefixes and short tails. */
.macro copier name, step
.global \name
.type \name,%function
.thumb_func
\name:
    cmp r2,#0
    beq 9f
.if \step > 1
    eor r3,r0,r1
    tst r3,#(\step-1)
    bne 8f
1:  tst r1,#(\step-1)
    beq 2f
    ldrb r3,[r1],#1
    strb r3,[r0],#1
    subs r2,#1
    bne 1b
    bx lr
2:  cmp r2,#\step
    blo 8f
.if \step == 32
    push.w {r4-r10,lr}
.endif
3:
.if \step == 32
    ldmia.w r1!,{r3-r10}
    stmia.w r0!,{r3-r10}
.elseif \step == 8
    ldrd r3,r12,[r1],#8
    strd r3,r12,[r0],#8
.else
    ldr r3,[r1],#4
    str r3,[r0],#4
.endif
    subs r2,#\step
    cmp r2,#\step
    bhs 3b
.if \step == 32
    pop.w {r4-r10,lr}
.endif
    cmp r2,#0
    beq 9f
.endif
8:  ldrb r3,[r1],#1
    strb r3,[r0],#1
    subs r2,#1
    bne 8b
9:  bx lr
.size \name,.-\name
.endm
copier copy_byte,1
copier copy_word,4
copier copy_double,8
copier copy_multi,32
