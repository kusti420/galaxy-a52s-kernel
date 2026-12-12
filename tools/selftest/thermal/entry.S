.text
.global _start
_start:
    ldr x0, =stack_end
    mov sp, x0
    ldr x0, =canary_area
    msr sp_el0, x0
    // QEMU virt RAM starts at 1 GiB. Normal memory allows unaligned C accesses.
    ldr x0, =level1
    msr ttbr0_el1, x0
    mov x0, #0xff
    msr mair_el1, x0
    ldr x0, =0x803519
    msr tcr_el1, x0
    dsb sy
    isb
    mrs x0, sctlr_el1
    orr x0, x0, #1
    bic x0, x0, #2
    msr sctlr_el1, x0
    isb
    bl cases
    mov x0, #0
    b finish
.global say
say:
    mov x1, x0
    mov x0, #4
    hlt #0xf000
    ret
.global finish
finish:
    sub sp, sp, #16
    mov x1, #0x26
    movk x1, #2, lsl #16
    stp x1, x0, [sp]
    mov x1, sp
    mov x0, #0x20
    hlt #0xf000
1:  b 1b
.bss
.balign 16
canary_area: .skip 4096
stack_base: .skip 65536
stack_end:
.text
.global memset
memset:
    mov x3, x0
    cbz x2, 2f
1:  strb w1, [x3], #1
    subs x2, x2, #1
    b.ne 1b
2:  ret

.section .data
.balign 4096
level1: .quad 0, 0x40000701
.skip 4080
