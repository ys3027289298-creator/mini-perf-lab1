CC ?= gcc
BASE ?= -D_POSIX_C_SOURCE=200809L -std=c11 -Wall -Wextra -Iinclude -g -O2 -MMD -fPIC
MODE ?= plain
ifeq ($(MODE),asan)
SAN := -fsanitize=address,undefined -fno-omit-frame-pointer
else
SAN :=
endif
CFLAGS := $(BASE) $(SAN)
LDFLAGS := $(SAN)

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/rotation_opt.o: src/rotation_opt.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o build/$(MODE)/rotation_opt.o
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o build/$(MODE)/rotation_opt.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o build/$(MODE)/rotation_opt.o $(LDFLAGS) -o $@

build/$(MODE)/test_rotation: tests/test_rotation.c build/$(MODE)/rotation_opt.o build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o build/$(MODE)/rotation_opt.o $(LDFLAGS) -o $@

build/$(MODE)/rotation_bench: bench/rotation_bench.c build/$(MODE)/rotation_opt.o build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o build/$(MODE)/rotation_opt.o $(LDFLAGS) -o $@

test: all build/$(MODE)/test_rotation
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_rotation
	python3 -I tests/test_rotation.py

test-rotation: build/$(MODE)/test_rotation
	./build/$(MODE)/test_rotation

bench-rotation: build/$(MODE)/rotation_bench
	./build/$(MODE)/rotation_bench

bench: all
	python3 bench/bench.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test test-rotation bench bench-rotation clean
