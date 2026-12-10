# REMS firmware, target build for REMS-DAQ-01 rev A (STM32G474RET6).
#
#   make            build/rems_fw.elf .bin .hex .map, print size and memory use
#   make bsp        compile BSP + TinyUSB objects only (no link)
#   make sections   objdump -h of the ELF (vector table placement check)
#   make verify     re-check AF numbers and copied ST constants against the
#                   ST headers (needs ST_HAL_G4)
#   make deps       clone the pinned dependency revisions into ./deps,
#                   then build with: make DEPS=deps
#   make flash-openocd | flash-dfu | flash-cubeprog   (see README.md)
#   make clean
#
# Portable code is taken from ../../core, ../../app and ../../drivers by
# wildcard, so parallel work packages never edit this file.

FW      := ../..
BUILD   := build
TARGET  := $(BUILD)/rems_fw
LDSCRIPT := stm32g474re_flash.ld

# ------------------------------------------------ external sources (read only)
DEPS        ?= /home/user
ST_CMSIS_G4 ?= $(DEPS)/stmicroelectronics/cmsis_device_g4
ST_HAL_G4   ?= $(DEPS)/stmicroelectronics/stm32g4xx_hal_driver
ARM_CMSIS   ?= $(DEPS)/arm-software/cmsis_5
TINYUSB     ?= $(DEPS)/hathach/tinyusb

# Pinned revisions (the ones this BSP was written and checked against).
REV_ST_CMSIS_G4 := 626ee412334a5ed2e5b320af5a8d77d69f03a558
REV_ST_HAL_G4   := a6001282dfacfff57e9710250f15e4333b578865
REV_ARM_CMSIS   := 55b19837f5703e418ca37894d5745b1dc05e4c91
REV_TINYUSB     := e16349565d7106e16e1217da4360a587093762cb

# ------------------------------------------------------------- toolchain
CROSS   ?= arm-none-eabi-
CC      := $(CROSS)gcc
OBJCOPY := $(CROSS)objcopy
OBJDUMP := $(CROSS)objdump
SIZE    := $(CROSS)size

ARCH    := -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=hard
DEFS    := -DSTM32G474xx -DCFG_TUSB_MCU=OPT_MCU_STM32G4
OPT     := -Os -g3 -ffunction-sections -fdata-sections -fno-common
CSTD    := -std=c11
DEPGEN  := -MMD -MP

# Vendor headers are system headers: their own warnings are not ours.
INC_VENDOR := -isystem $(ST_CMSIS_G4)/Include \
              -isystem $(ARM_CMSIS)/CMSIS/Core/Include \
              -isystem $(TINYUSB)/src
INC_OWN    := -I. -I$(FW)/include -I$(FW)/core -I$(FW)/app -I$(FW)/drivers

WARN_STRICT := -Wall -Wextra -Werror
WARN_BSP    := $(WARN_STRICT) -Wshadow -Wdouble-promotion -Wstrict-prototypes \
               -Wmissing-prototypes
# TinyUSB is compiled with the same warnings, minus -Werror and the extra
# BSP only checks, so a future upstream warning cannot break the build;
# `make` still prints any warning it emits.
WARN_VENDOR := -Wall -Wextra

CFLAGS_BASE   := $(ARCH) $(DEFS) $(OPT) $(DEPGEN)
CFLAGS_BSP    := $(CFLAGS_BASE) $(CSTD) $(WARN_BSP) $(INC_OWN) $(INC_VENDOR)
CFLAGS_FW     := $(CFLAGS_BASE) $(CSTD) $(WARN_STRICT) $(INC_OWN)
# TinyUSB uses GNU C (asm statements), so it gets gnu11 instead of c11.
CFLAGS_VENDOR := $(CFLAGS_BASE) -std=gnu11 $(WARN_VENDOR) -I. $(INC_VENDOR)

LDFLAGS := $(ARCH) -T$(LDSCRIPT) -nostartfiles --specs=nano.specs --specs=nosys.specs \
           -Wl,--gc-sections -Wl,-Map=$(TARGET).map -Wl,--cref \
           -Wl,--print-memory-usage
LDLIBS  := -lm

# --------------------------------------------------------------- sources
BSP_SRC  := startup_stm32g474.c bsp_clock.c hal_stm32.c usb_descriptors.c syscalls.c main.c
FW_SRC   := $(sort $(wildcard $(FW)/core/*.c) $(wildcard $(FW)/app/*.c) $(wildcard $(FW)/drivers/*.c))
TUSB_REL := tusb.c common/tusb_fifo.c device/usbd.c class/cdc/cdc_device.c \
            portable/st/stm32_fsdev/dcd_stm32_fsdev.c portable/st/stm32_fsdev/fsdev_common.c

BSP_OBJ  := $(patsubst %.c,$(BUILD)/bsp/%.o,$(BSP_SRC))
FW_OBJ   := $(patsubst $(FW)/%.c,$(BUILD)/fw/%.o,$(FW_SRC))
TUSB_OBJ := $(patsubst %.c,$(BUILD)/tinyusb/%.o,$(TUSB_REL))
OBJ      := $(BSP_OBJ) $(FW_OBJ) $(TUSB_OBJ)

FLASH_BYTES := 131072   # linked for 128 KiB (STM32G474RBT6 and RET6, see the .ld)
RAM_BYTES   := 131072

.PHONY: all bsp fw sections verify deps clean flash-openocd flash-dfu flash-cubeprog
all: $(TARGET).bin $(TARGET).hex
	@$(SIZE) -A -x $(TARGET).elf | grep -E '^\.(isr_vector|text|rodata|data|bss|noinit) '
	@$(SIZE) $(TARGET).elf
	@$(SIZE) $(TARGET).elf | awk 'NR==2 { fl=$$1+$$2; ram=$$2+$$3; \
	  printf "flash %d B of %d (%.2f %%), static RAM %d B of %d (%.2f %%), plus 8 KiB stack and 2 KiB heap reserve\n", \
	  fl, $(FLASH_BYTES), 100.0*fl/$(FLASH_BYTES), ram, $(RAM_BYTES), 100.0*ram/$(RAM_BYTES) }'

bsp: $(BSP_OBJ) $(TUSB_OBJ)
	@echo "BSP and TinyUSB objects compiled: $(words $(BSP_OBJ)) + $(words $(TUSB_OBJ))"

fw: $(FW_OBJ)
	@echo "portable objects compiled: $(words $(FW_OBJ))"

$(BUILD)/bsp/%.o: %.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS_BSP) -c $< -o $@

$(BUILD)/fw/%.o: $(FW)/%.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS_FW) -c $< -o $@

$(BUILD)/tinyusb/%.o: $(TINYUSB)/src/%.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS_VENDOR) -c $< -o $@

$(TARGET).elf: $(OBJ) $(LDSCRIPT)
	@mkdir -p $(dir $@)
	$(CC) $(LDFLAGS) $(OBJ) $(LDLIBS) -o $@

$(TARGET).bin: $(TARGET).elf
	$(OBJCOPY) -O binary $< $@

$(TARGET).hex: $(TARGET).elf
	$(OBJCOPY) -O ihex $< $@

sections: $(TARGET).elf
	$(OBJDUMP) -h $<

verify:
	@ST_HAL_G4="$(ST_HAL_G4)" ST_CMSIS_G4="$(ST_CMSIS_G4)" sh ./verify_constants.sh

# ------------------------------------------------------- dependencies
define fetch_rev
	mkdir -p $(1) && git -C $(1) init -q && \
	git -C $(1) fetch -q --depth 1 $(2) $(3) && git -C $(1) checkout -q FETCH_HEAD
endef

deps:
	$(call fetch_rev,deps/stmicroelectronics/cmsis_device_g4,https://github.com/STMicroelectronics/cmsis_device_g4.git,$(REV_ST_CMSIS_G4))
	$(call fetch_rev,deps/stmicroelectronics/stm32g4xx_hal_driver,https://github.com/STMicroelectronics/stm32g4xx_hal_driver.git,$(REV_ST_HAL_G4))
	$(call fetch_rev,deps/arm-software/cmsis_5,https://github.com/ARM-software/CMSIS_5.git,$(REV_ARM_CMSIS))
	$(call fetch_rev,deps/hathach/tinyusb,https://github.com/hathach/tinyusb.git,$(REV_TINYUSB))
	@echo "now build with: make DEPS=deps"

# ------------------------------------------- programming (needs a board)
flash-openocd: $(TARGET).elf
	openocd -f interface/stlink.cfg -f target/stm32g4x.cfg \
	        -c "program $(TARGET).elf verify reset exit"

flash-dfu: $(TARGET).bin
	dfu-util -a 0 -s 0x08000000:leave -D $(TARGET).bin

flash-cubeprog: $(TARGET).hex
	STM32_Programmer_CLI -c port=SWD -w $(TARGET).hex -v -rst

clean:
	rm -rf $(BUILD)

-include $(OBJ:.o=.d)
