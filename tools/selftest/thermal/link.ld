ENTRY(_start)
SECTIONS {
 . = 0x40200000;
 .text : { *(.text*) }
 .rodata : { *(.rodata*) }
 .data : { *(.data*) }
 .bss : { *(.bss*) *(COMMON) }
 /DISCARD/ : { *(.eh_frame*) *(__mcount_loc) *(.discard*) *(__bug_table) *(.note*) }
}
