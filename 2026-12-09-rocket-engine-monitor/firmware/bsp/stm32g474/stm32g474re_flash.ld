/*
 * stm32g474re_flash.ld : GNU ld script for the STM32G474RET6 on REMS-DAQ-01.
 *
 * Memory sizes and where they come from:
 *   FLASH linked for 128 KiB at 0x08000000
 *     stm32g474xx.h: FLASH_BASE 0x08000000 "FLASH (up to 512 kB)".
 *     cmsis_device_g4 Source/Templates/iar/linker/stm32g474xx_flash.icf:
 *     ROM 0x08000000 .. 0x0807FFFF. The "E" in RET6 is the 512 KiB option,
 *     "B" in RBT6 the 128 KiB option (same DS12288 datasheet and pinout).
 *     JLCPCB assembly fits the RBT6 (the RET6 had no stock, BOM issue
 *     I-21), so the image is linked for 128 KiB: the link fails if the
 *     code ever outgrows the smaller part, and one image runs on both.
 *     The firmware never writes the internal flash.
 *     At boot the BSP copies the factory flash size word (FLASHSIZE_BASE,
 *     0x1FFF75E0, in KiB) into bsp_flash_kib so a debugger can confirm it.
 *   RAM 128 KiB at 0x20000000, one contiguous block:
 *     SRAM1 80 KiB (0x20000000) + SRAM2 16 KiB (0x20014000) + the 32 KiB
 *     CCM SRAM alias that follows SRAM2 (0x20018000 .. 0x2001FFFF).
 *     stm32g474xx.h gives SRAM1 80 KiB, SRAM2 16 KiB at 0x20014000 and
 *     CCMSRAM 32 KiB; the ST IAR template stm32g474xx_flash.icf places RAM
 *     at 0x20000000 .. 0x2001FFFF, which confirms the contiguous alias.
 *
 * The stack sits at the top of RAM and grows down. The heap starts after
 * .bss/.noinit and grows up; _sbrk in syscalls.c refuses to cross into the
 * reserved stack area. The final ASSERT fails the link if .data + .bss +
 * heap + stack reservation do not fit.
 */

ENTRY(Reset_Handler)

MEMORY
{
  FLASH (rx)  : ORIGIN = 0x08000000, LENGTH = 128K   /* RBT6 and RET6, see above */
  RAM   (rwx) : ORIGIN = 0x20000000, LENGTH = 128K
}

_estack          = ORIGIN(RAM) + LENGTH(RAM);
_min_stack_size  = 0x2000;   /* 8 KiB reserved for the main stack  */
_min_heap_size   = 0x0800;   /* 2 KiB reserved for newlib, if used */

SECTIONS
{
  /* Vector table first: the core fetches SP and PC from 0x08000000. */
  .isr_vector :
  {
    . = ALIGN(512);           /* VTOR alignment for 118 entries */
    _svectors = .;
    KEEP(*(.isr_vector))
    . = ALIGN(4);
  } > FLASH

  .text :
  {
    . = ALIGN(4);
    *(.text)
    *(.text*)
    *(.glue_7)
    *(.glue_7t)
    *(.eh_frame)
    KEEP(*(.init))
    KEEP(*(.fini))
    . = ALIGN(4);
    _etext = .;
  } > FLASH

  .rodata :
  {
    . = ALIGN(4);
    *(.rodata)
    *(.rodata*)
    . = ALIGN(4);
  } > FLASH

  .ARM.extab : { *(.ARM.extab* .gnu.linkonce.armextab.*) } > FLASH
  .ARM.exidx :
  {
    __exidx_start = .;
    *(.ARM.exidx*)
    __exidx_end = .;
  } > FLASH

  .preinit_array :
  {
    PROVIDE_HIDDEN(__preinit_array_start = .);
    KEEP(*(.preinit_array*))
    PROVIDE_HIDDEN(__preinit_array_end = .);
  } > FLASH

  .init_array :
  {
    PROVIDE_HIDDEN(__init_array_start = .);
    KEEP(*(SORT(.init_array.*)))
    KEEP(*(.init_array*))
    PROVIDE_HIDDEN(__init_array_end = .);
  } > FLASH

  .fini_array :
  {
    PROVIDE_HIDDEN(__fini_array_start = .);
    KEEP(*(SORT(.fini_array.*)))
    KEEP(*(.fini_array*))
    PROVIDE_HIDDEN(__fini_array_end = .);
  } > FLASH

  /* Load address of the .data initialisers in flash. */
  _sidata = LOADADDR(.data);

  .data :
  {
    . = ALIGN(4);
    _sdata = .;
    *(.data)
    *(.data*)
    *(.RamFunc)
    *(.RamFunc*)
    . = ALIGN(4);
    _edata = .;
  } > RAM AT > FLASH

  .bss (NOLOAD) :
  {
    . = ALIGN(4);
    _sbss = .;
    __bss_start__ = _sbss;
    *(.bss)
    *(.bss*)
    *(COMMON)
    . = ALIGN(4);
    _ebss = .;
    __bss_end__ = _ebss;
  } > RAM

  /* Survives a reset (not zeroed): fault record for post mortem. */
  .noinit (NOLOAD) :
  {
    . = ALIGN(4);
    *(.noinit)
    *(.noinit*)
    . = ALIGN(8);
  } > RAM

  /* Heap starts here; _sbrk limits it to _heap_limit. */
  PROVIDE(end = .);
  PROVIDE(_end = .);
  _heap_start = .;
  _heap_limit = _estack - _min_stack_size;

  ASSERT(_heap_start + _min_heap_size <= _heap_limit,
         "RAM overflow: .data + .bss + .noinit + heap + stack exceed 128 KiB")

  .ARM.attributes 0 : { *(.ARM.attributes) }
}
