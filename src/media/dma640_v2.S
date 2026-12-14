.syntax unified
.thumb
.text
.balign 4
/* Eight complete rows per call, without a destination read. Each palette
 * entry has one expanded Y word followed by one expanded interleaved UV word. */
.global bars8
.type bars8,%function
.thumb_func
bars8:
    push.w {r4-r10,lr}
    add.w r10,r3,#8
1:  and r4,r3,#28
    cmp r4,#16
    ite eq
    addeq.w r9,r2,#64
    movne r9,r2
    mov.w r12,#8
2:  ldr r4,[r9],#4
    mov r5,r4
    mov r6,r4
    mov r7,r4
    mov r8,r4
.rept 4
    stmia r0!,{r4-r8}
.endr
    ldr r4,[r9],#4
    mov r5,r4
    mov r6,r4
    mov r7,r4
    mov r8,r4
.rept 4
    stmia r1!,{r4-r8}
.endr
    subs.w r12,r12,#1
    bne 2b
    adds r3,#1
    cmp r3,r10
    bne 1b
    pop.w {r4-r10,pc}
.size bars8,.-bars8

/* r0=Y, r1=UV. Match the four byte loads per two pixels in nv65_pairs. */
.global read16
.type read16,%function
.thumb_func
read16:
    push {r4,r5,r6,lr}
    movw r2,#5120
    movs r3,#0
1:  ldrb r4,[r1],#1
    ldrb r5,[r1],#1
    ldrb r6,[r0],#1
    add r3,r4
    add r3,r5
    ldrb r4,[r0],#1
    add r3,r6
    add r3,r4
    subs r2,#1
    bne 1b
    mov r0,r3
    pop {r4,r5,r6,pc}
.size read16,.-read16
