# REMS firmware, host build: unit tests and SIL simulator.
# Target build (STM32G474) lives in bsp/stm32g474/Makefile.
#
#   make test   build and run every test/test_*.c
#   make sil    build build/rems_sil
#
# Link sets (by file name, so parallel work packages never edit this file):
#   test/test_core_*.c  core/*.c                         (core has no hal or driver deps)
#   test/test_drv_*.c   core + drivers + sim (no sil_main)
#   test/test_sil_*.c   core + app + drivers + sim (no sil_main)
#   build/rems_sil      core + app + drivers + sim

CC     ?= cc
BUILD  := build
INC    := -Iinclude -Icore -Iapp -Idrivers -Isim -Itest -I$(BUILD)
CFLAGS := -std=c11 -Wall -Wextra -Werror -Wshadow -Wdouble-promotion -Wpedantic \
          -O1 -g -fno-omit-frame-pointer $(INC)
SAN    := -fsanitize=address,undefined -fno-sanitize-recover=all
LDLIBS := -lm

CORE := $(wildcard core/*.c)
APP  := $(wildcard app/*.c)
DRV  := $(wildcard drivers/*.c)
SIM  := $(filter-out sim/sil_main.c,$(wildcard sim/*.c))

T_CORE := $(patsubst test/%.c,$(BUILD)/%,$(wildcard test/test_core_*.c))
T_DRV  := $(patsubst test/%.c,$(BUILD)/%,$(wildcard test/test_drv_*.c))
T_SIL  := $(patsubst test/%.c,$(BUILD)/%,$(wildcard test/test_sil_*.c))
TESTS  := $(T_CORE) $(T_DRV) $(T_SIL)
VEC_H  := $(BUILD)/icd_vectors.h

.PHONY: all test sil clean
all: test sil

$(BUILD):
	mkdir -p $(BUILD)

$(VEC_H): ../docs/icd_vectors.json $(wildcard test/gen_vectors.py) | $(BUILD)
	python3 test/gen_vectors.py $< $@

$(T_CORE): $(BUILD)/%: test/%.c $(CORE) $(VEC_H) | $(BUILD)
	$(CC) $(CFLAGS) $(SAN) $< $(CORE) -o $@ $(LDLIBS)

$(T_DRV): $(BUILD)/%: test/%.c $(CORE) $(DRV) $(SIM) | $(BUILD)
	$(CC) $(CFLAGS) $(SAN) $< $(CORE) $(DRV) $(SIM) -o $@ $(LDLIBS)

$(T_SIL): $(BUILD)/%: test/%.c $(CORE) $(APP) $(DRV) $(SIM) | $(BUILD)
	$(CC) $(CFLAGS) $(SAN) $< $(CORE) $(APP) $(DRV) $(SIM) -o $@ $(LDLIBS)

test: $(TESTS)
	@set -e; for t in $(TESTS); do echo "== $$t"; ./$$t; done; echo "ALL TESTS PASSED ($(words $(TESTS)) executables)"

sil: $(BUILD)/rems_sil
$(BUILD)/rems_sil: $(CORE) $(APP) $(DRV) $(SIM) sim/sil_main.c | $(BUILD)
	$(CC) $(CFLAGS) -O2 $^ -o $@ $(LDLIBS)

clean:
	rm -rf $(BUILD)
