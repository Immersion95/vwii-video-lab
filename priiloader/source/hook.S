/* Replace the second VIWaitForRetrace call with this ABI-transparent
 * trampoline. Tail-call the ORIGINAL function with the original context. */
.section .text.hook,"ax",@progbits
.globl hook
.type hook,@function
hook:
    stwu 1,-176(1)
    stw 0,8(1)
    stmw 2,12(1)
    mflr 0
    stw 0,160(1)
    mfcr 0
    stw 0,132(1)
    mfctr 0
    stw 0,136(1)
    mfxer 0
    stw 0,140(1)
    bl apply_bt601
    lwz 0,140(1)
    mtxer 0
    lwz 0,136(1)
    mtctr 0
    lwz 0,132(1)
    mtcrf 255,0
    lwz 0,160(1)
    mtlr 0
    lmw 2,12(1)
    lwz 0,8(1)
    addi 1,1,176
    .globl tail_branch
tail_branch:
    b original_wait
.size hook,.-hook
