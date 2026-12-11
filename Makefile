CC ?= gcc
BASE ?= -D_POSIX_C_SOURCE=200809L -std=c11 -Wall -Wextra -Iinclude -g -O2 -MMD -fPIC -pthread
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

build/$(MODE)/argmin_opt.o: src/argmin_opt.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o build/$(MODE)/argmin_opt.o
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o build/$(MODE)/argmin_opt.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o build/$(MODE)/argmin_opt.o $(LDFLAGS) -o $@

build/$(MODE)/test_argmin: tests/test_argmin.c build/$(MODE)/argmin_opt.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/argmin_opt.o $(LDFLAGS) -o $@

build/$(MODE)/test_argmin_kernels: tests/test_argmin_kernels.c src/argmin_opt.c | build/$(MODE)
	$(CC) $(CFLAGS) -Isrc $< $(LDFLAGS) -o $@

test: all build/$(MODE)/test_argmin_kernels
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_argmin_kernels

test-argmin: build/$(MODE)/test_argmin
	./build/$(MODE)/test_argmin

test-argmin-kernels: build/$(MODE)/test_argmin_kernels
	./build/$(MODE)/test_argmin_kernels

bench: all
	python3 bench/bench.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench clean
