/* Private non-overlapping 16-byte multiples only, including the copy baseline. */
.syntax unified
.thumb
.text
.balign 4
.global lb3_copy
.type lb3_copy,%function
.thumb_func
lb3_copy:
    push {r4-r6,lr}
1:  ldmia r0!,{r3-r6}
    stmia r1!,{r3-r6}
    subs r2,#16
    bne 1b
    pop {r4-r6,pc}
.size lb3_copy,.-lb3_copy
