# Host build of the portable library, tests and tools.
#   make test       unit tests (warnings are errors)
#   make sanitize   unit tests under AddressSanitizer + UBSan
#   make replay     tool used by tests/test_crosscheck.py
#   make bench      host micro-benchmark
#   make stm32      cross-compile the STM32F4 port (needs arm-none-eabi-gcc)

CC ?= cc
CFLAGS ?= -std=c11 -O2 -Wall -Wextra -Wpedantic -Wshadow -Wconversion -Werror -Iinclude
BUILD := build
SRC := src/et_detect.c src/et_recorder.c src/et_crc.c src/et_dump.c

.PHONY: all test sanitize replay bench stm32 legacy clean
all: test replay

$(BUILD):
	mkdir -p $(BUILD)

$(BUILD)/test_main: $(SRC) test/test_main.c include/embedtrace.h | $(BUILD)
	$(CC) $(CFLAGS) $(SRC) test/test_main.c -o $@

$(BUILD)/replay: $(SRC) test/replay.c include/embedtrace.h | $(BUILD)
	$(CC) $(CFLAGS) $(SRC) test/replay.c -o $@

$(BUILD)/bench: $(SRC) test/bench.c include/embedtrace.h | $(BUILD)
	$(CC) $(CFLAGS) $(SRC) test/bench.c -o $@

test: $(BUILD)/test_main
	./$(BUILD)/test_main

sanitize: | $(BUILD)
	$(CC) $(CFLAGS) -O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer $(SRC) test/test_main.c -o $(BUILD)/test_san
	./$(BUILD)/test_san

replay: $(BUILD)/replay

bench: $(BUILD)/bench
	./$(BUILD)/bench

legacy: | $(BUILD)
	$(CC) -std=c11 -Wall -Wextra -Werror legacy_v1/recorder.c legacy_v1/test_recorder.c -o $(BUILD)/legacy_v1
	./$(BUILD)/legacy_v1

stm32:
	$(MAKE) -C port/stm32f4

clean:
	rm -rf $(BUILD)
	$(MAKE) -C port/stm32f4 clean
