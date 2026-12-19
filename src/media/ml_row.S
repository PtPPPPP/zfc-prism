/* Validated active NV16 widths only. Both are multiples of 16 bytes. */
.syntax unified
.thumb
.text
.balign 4
.global ml_row
.type ml_row,%function
.thumb_func
ml_row:
    push.w {r4-r10,lr}
1:  ldmia.w r1!,{r3-r10}
    stmia.w r0!,{r3-r10}
    subs r2,#32
    cmp r2,#32
    bhs 1b
    cbz r2,2f
    ldmia.w r1!,{r3-r6}
    stmia.w r0!,{r3-r6}
2:  pop.w {r4-r10,pc}
.size ml_row,.-ml_row
