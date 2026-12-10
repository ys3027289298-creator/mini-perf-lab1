# -*- coding: utf-8 -*-
# mini-perf-lab1 构建：lab1 六十余例程 + 快排专项（quick_fast 内核 /
# 专项 C 自检 / malloc 堆插桩 / Python 验收 / 规模扫描 / 批处理服务）。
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
# 快排热循环单独提优化等级（最后一个 -O 生效，覆盖 BASE 里的 -O2）；
# 不使用 -march=native，保证产物在同架构普通机器上可移植。
QUICK_CFLAGS := $(CFLAGS) -O3
PY ?= python3 -I

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 \
     build/$(MODE)/test_quick_fast build/$(MODE)/heap_check_quick

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c include/perf1.h include/quick_fast.h | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/quick_fast.o: src/quick_fast.c include/quick_fast.h | build/$(MODE)
	$(CC) $(QUICK_CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o build/$(MODE)/quick_fast.o
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o \
		build/$(MODE)/quick_fast.o include/perf1.h | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o build/$(MODE)/quick_fast.o $(LDFLAGS) -o $@

build/$(MODE)/test_quick_fast: tests/test_quick_fast.c build/$(MODE)/quick_fast.o \
		build/$(MODE)/perf1.o include/quick_fast.h include/perf1.h | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/quick_fast.o build/$(MODE)/perf1.o $(LDFLAGS) -o $@

build/$(MODE)/heap_check_quick: tests/heap_check_quick.c build/$(MODE)/quick_fast.o \
		include/quick_fast.h | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/quick_fast.o -ldl $(LDFLAGS) -o $@

test: all
	./build/$(MODE)/test_perf1 | tail -n 2
	./build/$(MODE)/test_quick_fast | tail -n 3
ifeq ($(MODE),plain)
	# malloc 插桩与 ASan 分配器冲突，堆占用检查只在 plain 模式运行
	./build/$(MODE)/heap_check_quick | tail -n 4
	$(PY) tests/test_quick_py.py
	$(PY) tests/marshal_check_quick.py
	$(PY) tests/test_server_quick.py
endif

# 旧基线 bench（含所有慢实现）+ 快排任务的权威验收
bench: all
	python3 bench/bench.py
	$(PY) bench/accept_quick.py

# 快排专项：逐条对照任务验收（两次封送 / 40us@2k / 50ms@1M / 正确性 / 堆 / 有序逆序）
accept: all
	$(PY) bench/accept_quick.py

scale-sweep: all
	$(PY) bench/scale_sweep_quick.py

serve: all
	$(PY) bench/run_quick_server.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench accept scale-sweep serve clean
