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

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 build/$(MODE)/test_fast build/$(MODE)/heap_check

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/p1_fast.o: src/p1_fast.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o build/$(MODE)/p1_fast.o
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o $(LDFLAGS) -o $@

build/$(MODE)/test_fast: tests/test_fast.c build/$(MODE)/p1_fast.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/p1_fast.o $(LDFLAGS) -o $@

build/$(MODE)/heap_check: tests/heap_check.c build/$(MODE)/p1_fast.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/p1_fast.o $(LDFLAGS) -ldl -o $@

test: all
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_fast
	./build/$(MODE)/heap_check

bench: all
	python3 bench/bench.py

# 五条验收：C 全量自检 + 堆峰值插桩 + Python 口径的 8000/600000 时限与负数正确性
accept: all
	python3 -I bench/accept_criteria.py

# 一键全部门禁：干净重建 -> C 测试 -> 堆检查 -> 五条验收
verify: clean test accept

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench accept verify clean
