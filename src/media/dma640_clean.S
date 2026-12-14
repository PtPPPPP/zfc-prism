.syntax unified
.thumb
.text
.balign 4
.global dma_clean
.type dma_clean,%function
.thumb_func
dma_clean:
    push {r4,lr}
    movw r3,#0xc1e4
    movt r3,#0x1002
    dsb sy
    blx r3
    dsb sy
    pop {r4,pc}
.size dma_clean,.-dma_clean
