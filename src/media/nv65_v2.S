.syntax unified
.thumb
.text
.balign 4
/* Keep the loop independent of compiler scheduling and memory latency. */
.global lb2_count
.type lb2_count,%function
.thumb_func
lb2_count:
1:  subs r0,#1
    bne 1b
    bx lr
.size lb2_count,.-lb2_count

.global lb2_scan
.type lb2_scan,%function
.thumb_func
lb2_scan:
    movw r2,#4096
1:  ldr r3,[r0]
    add r0,r1
    subs r2,#1
    bne 1b
    dsb sy
    bx lr
.size lb2_scan,.-lb2_scan

/* r4 retains the sample tag across the stock timer. The host can observe
 * this symbol in QEMU. No test flags, alternate clocks or branches on card. */
.global lb2_now
.type lb2_now,%function
.thumb_func
lb2_now:
    push {r4,lr}
    sub sp,#8
    mov r4,r0
    mov r0,sp
    movw r3,#0x6709
    movt r3,#0x101d
    blx r3
.global lb2_stamp
lb2_stamp:
    ldrd r0,r1,[sp]
    add sp,#8
    pop {r4,pc}
.size lb2_now,.-lb2_now
