/* ARMv7-A Thumb-2, integer only. Table header: 512 x (4 weights, 2 byte offsets).
 * Nodes pack Y at 23, Cr at 12 and Cb at 0. 8-bit inputs, 9-bit end nodes.
 * 64-bit multiply-accumulate retains all Y bits. Cr can carry into bit 23
 * only AFTER combining chroma from both pixels, after Y has been consumed.
 * Arguments match nv65_pairs. r5 holds a weight, end of Y is on the stack.
 */
.syntax unified
.thumb
.text
.balign 4
.global nv33_pairs
.type nv33_pairs,%function
.thumb_func
nv33_pairs:
    push.w {r4-r11,lr}
    ldr r4,[sp,#36]
    ldr r5,[sp,#40]
    add r5,r1,r5,lsl #1
    push {r5}
.Lpair33:
    ldrb r9,[r2],#1
    ldrb r8,[r2],#1
    and r7,r9,#7
    and r10,r8,#7
    add r7,r7,r10,lsl #3
    add r7,r0,r7,lsl #6
    lsr r6,r8,#3
    add r6,r6,r6,lsl #5
    add r6,r6,r9,lsr #3
    add r6,r6,r6,lsl #5
    add r6,r0,r6,lsl #2
    add.w r6,r6,#4096

.macro pixel33 lo
    ldrb r8,[r1],#1
    and r9,r8,#7
    add r9,r7,r9,lsl #3
    lsr r8,r8,#3
    add r8,r6,r8,lsl #2
    ldrb r5,[r9]
    ldr lr,[r8]
    umull \lo,r11,lr,r5
    ldrh lr,[r9,#4]
    ldrb r5,[r9,#1]
    ldr lr,[r8,lr]
    umlal \lo,r11,lr,r5
    ldrh lr,[r9,#6]
    ldrb r5,[r9,#2]
    ldr lr,[r8,lr]
    umlal \lo,r11,lr,r5
    /* Fourth vertex always + (1+33+1089)*4 = 4492 */
    add.w r8,r8,#4096
    ldrb r5,[r9,#3]
    ldr lr,[r8,#396]
    umlal \lo,r11,lr,r5
    lsrs.w r5,\lo,#26
    adc.w r5,r5,r11,lsl #6
    strb r5,[r3],#1
.endm
    pixel33 r10
    pixel33 r12
    /* Cr of the pair needs bit 23. Discard both Y residues before summing. */
    bic r10,r10,#0x800000
    bic r12,r12,#0x800000
    add r10,r10,r12
    add r10,r10,#0x8000
    add r10,r10,#8
    lsr r11,r10,#4
    lsr r10,r10,#16
    strb r11,[r4],#1
    strb r10,[r4],#1
    ldr r5,[sp]
    cmp r1,r5
    bne .Lpair33
    add sp,#4
    pop.w {r4-r11,pc}
.size nv33_pairs,.-nv33_pairs
