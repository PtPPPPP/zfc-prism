/* ARMv7-A integer only. void nv65_pairs(table, srcY, srcUV, dstY, dstUV, pairs).
 * Private non-overlapping tight planes. Validate in the C caller.
 * 64 x 8 byte fraction offsets followed by packed [Y:10 Cr:11 Cb:11] nodes.
 * Each pixel sums 4 nodes; the UV pair sums 8. No inter-field carries. */
.syntax unified
.thumb
.text
.balign 4
.global nv65_pairs
.type nv65_pairs,%function
.thumb_func
nv65_pairs:
    push.w {r4-r11,lr}
    ldr r4, [sp,#36]
    ldr r5, [sp,#40]
.Lpair:
.ifdef NV65_ROW_INDEX
    ldrh r7,[r2]
    add.w r8,r0,#0x110000
    ldrh.w r7,[r8,r7,lsl #1]
    cbz r7,.Lregular
    add r2,#2
    add r8,r0,r7,lsl #10
    ldrb r7,[r1],#1
    ldrb r9,[r1],#1
    ldr r6,[r8,r7,lsl #2]
    ldr r10,[r8,r9,lsl #2]
    b .Lcombine
.Lregular:
.endif
    add.w r6,r0,#512
    ldrb r7,[r2],#1
    ldrb r8,[r2],#1
    and r9,r7,#3
    and r10,r8,#3
    add r9,r9,r10,lsl #2
    add r9,r0,r9,lsl #5
    lsr r8,r8,#2
    add r8,r8,r8,lsl #6
    add r8,r8,r7,lsr #2
    add r8,r8,r8,lsl #6
    add r8,r6,r8,lsl #2
.macro pixel acc
    ldrb r7,[r1],#1
    and r10,r7,#3
    bic r7,r7,#3
    add r10,r9,r10,lsl #3
    add r7,r8,r7
    ldrh r11,[r10]
    ldrh r12,[r10,#2]
    ldrh lr,[r10,#4]
    ldr \acc,[r7]
    ldr r11,[r7,r11,lsl #2]
    ldr r12,[r7,r12,lsl #2]
    ldr lr,[r7,lr,lsl #2]
    add \acc,\acc,r11
    add r12,r12,lr
    add \acc,\acc,r12
.endm
    pixel r10
    /* Reuse the node-base register for the first packed sum. */
    mov r6,r10
    pixel r10
.Lcombine:
    add r7,r6,r10
    add r6,r6,#0x800000
    add r10,r10,#0x800000
    lsr r6,r6,#24
    lsr r10,r10,#24
    strb r6,[r3],#1
    strb r10,[r3],#1
    add r7,r7,#4
    add r7,r7,#8192
    lsr r8,r7,#3
    lsr r7,r7,#14
    strb r8,[r4],#1
    strb r7,[r4],#1
    subs r5,r5,#1
    bne .Lpair
    pop.w {r4-r11,pc}
.size nv65_pairs,.-nv65_pairs
