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

CORE_OBJS := build/$(MODE)/perf1.o build/$(MODE)/sort_fast.o

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 build/$(MODE)/test_sort_fast

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/sort_fast.o: src/sort_fast.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: $(CORE_OBJS)
	$(CC) -shared $(CORE_OBJS) $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c $(CORE_OBJS) | build/$(MODE)
	$(CC) $(CFLAGS) $< $(CORE_OBJS) $(LDFLAGS) -o $@

build/$(MODE)/test_sort_fast: tests/test_sort_fast.c $(CORE_OBJS) | build/$(MODE)
	$(CC) $(CFLAGS) $< $(CORE_OBJS) $(LDFLAGS) -o $@

build/$(MODE)/bench_sort_fast: bench/sort_fast_bench.c $(CORE_OBJS) | build/$(MODE)
	$(CC) $(CFLAGS) $< $(CORE_OBJS) $(LDFLAGS) -o $@

test: all
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_sort_fast

test-py: all
	python3 -I tests/test_sort_fast.py

bench: all
	python3 bench/bench.py

# 排序题五条验收：C 全规模对拍/计时 + Python ctypes 零拷贝验收。
bench-fast: all build/$(MODE)/bench_sort_fast
	./build/$(MODE)/bench_sort_fast
	python3 -I bench/bench_sort_fast.py

bench-sort-c: all build/$(MODE)/bench_sort_fast
	./build/$(MODE)/bench_sort_fast

bench-sort-py: all
	python3 -I bench/bench_sort_fast.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench bench-fast bench-sort-c bench-sort-py clean
