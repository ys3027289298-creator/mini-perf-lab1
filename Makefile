CC ?= gcc
BASE ?= -D_POSIX_C_SOURCE=200809L -std=c11 -Wall -Wextra -Iinclude -g -MMD -fPIC
# 默认 O2 保可移植；make OPT=native 用 O3 + 本机指令集冲基准
OPT ?= O2
ifeq ($(OPT),native)
OPTFLAGS := -O3 -march=native
else
OPTFLAGS := -O2
endif
MODE ?= plain
ifeq ($(MODE),asan)
SAN := -fsanitize=address,undefined -fno-omit-frame-pointer
else
SAN :=
endif
CFLAGS := $(BASE) $(OPTFLAGS) $(SAN)
LDFLAGS := $(SAN)

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 build/$(MODE)/fast_bench

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/fast_sort.o: src/fast_sort.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o build/$(MODE)/fast_sort.o
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o build/$(MODE)/fast_sort.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o build/$(MODE)/fast_sort.o $(WRAP_LDFLAGS) $(LDFLAGS) -o $@

# fast_bench 用 --wrap 接管 malloc 系列，单独统计排序自身的堆峰值
WRAP_LDFLAGS := -Wl,--wrap=malloc,--wrap=calloc,--wrap=realloc,--wrap=free,--wrap=posix_memalign
build/$(MODE)/fast_bench: bench/fast_bench.c build/$(MODE)/perf1.o build/$(MODE)/fast_sort.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o build/$(MODE)/fast_sort.o $(WRAP_LDFLAGS) -lm -o $@

test: all
	./build/$(MODE)/test_perf1

bench: all
	python3 bench/bench.py
	python3 bench/fast_bench.py
	./build/$(MODE)/fast_bench

fastbench: build/$(MODE)/fast_bench
	./build/$(MODE)/fast_bench

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench clean
