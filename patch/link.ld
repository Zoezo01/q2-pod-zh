SECTIONS {
  . = 0xb00000;
  .text : { *(.text*) }
  .rodata : { *(.rodata*) }
  /* Writable state, past the payload text, which the builder maps read-only: the statics with an
   * initial value, then the zero-filled ones. */
  .data 0xc30000 : { __scratch_start = .; *(.data*) *(.sdata*) *(.got) }
  .scratch (NOLOAD) : { *(.scratch) *(.bss*) __scratch_end = .; }
  /DISCARD/ : { *(.comment) *(.note*) *(.pdr) *(.mdebug*) *(.MIPS.abiflags) *(.reginfo) }
}
