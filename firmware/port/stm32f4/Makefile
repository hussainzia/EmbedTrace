# Cross-build of the observer image. Compile/link check only: the image has
# not been flashed or measured on a board.
CC := arm-none-eabi-gcc
SIZE := arm-none-eabi-size
CFLAGS := -mcpu=cortex-m4 -mthumb -mfloat-abi=soft -Os -std=c11 -ffreestanding \
          -ffunction-sections -fdata-sections -Wall -Wextra -Werror \
          -include et_port_config.h -I. -I../../include
LDFLAGS := -T link.ld -nostartfiles --specs=nano.specs --specs=nosys.specs -Wl,--gc-sections
SRC := observer.c startup.c ../../src/et_detect.c ../../src/et_recorder.c ../../src/et_crc.c ../../src/et_dump.c
BUILD := build

$(BUILD)/embedtrace_observer.elf: $(SRC) link.ld stm32f4_regs.h et_port_config.h
	mkdir -p $(BUILD)
	$(CC) $(CFLAGS) $(SRC) $(LDFLAGS) -Wl,-Map=$(BUILD)/observer.map -o $@
	$(SIZE) $@

clean:
	rm -rf $(BUILD)
.PHONY: clean
