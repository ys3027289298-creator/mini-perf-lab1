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

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 build/$(MODE)/test_sample build/$(MODE)/test_sample_trap

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o
	$(CC) -shared $< $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o $(LDFLAGS) -o $@

build/$(MODE)/test_sample: tests/test_sample.c build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o $(LDFLAGS) -o $@

# 拦截 calloc 的变体：验证 k<=32 的采样路径零堆分配
build/$(MODE)/test_sample_trap: tests/test_sample.c build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) -DP1_MALLOC_TRAP $< build/$(MODE)/perf1.o $(LDFLAGS) -o $@

test: all
	./build/$(MODE)/test_perf1 >/dev/null
	./build/$(MODE)/test_sample
	./build/$(MODE)/test_sample_trap

bench: all
	python3 bench/bench.py

bench-sample: all
	python3 bench/bench_sample.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench bench-sample clean
