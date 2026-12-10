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

build/$(MODE)/p1_fast.o: src/p1_fast.c include/p1_fast.h | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o build/$(MODE)/p1_fast.o
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o $(LDFLAGS) -o $@

build/$(MODE)/test_fast: tests/test_fast.c build/$(MODE)/p1_fast.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/p1_fast.o $(LDFLAGS) -o $@

build/$(MODE)/heap_check: tests/heap_check.c build/$(MODE)/p1_fast.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/p1_fast.o -ldl $(LDFLAGS) -o $@

test: all
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_fast
ifeq ($(MODE),plain)
	# malloc 插桩与 ASan 分配器冲突，堆占用验证只在 plain 模式运行
	./build/$(MODE)/heap_check
	# Python 经 ctypes 加载 .so；ASan 运行时无法注入未插桩的 python，故 Python 测试只在 plain 跑
	python3 -I tests/test_py.py
	python3 -I tests/marshal_check.py
	python3 -I tests/test_server.py
endif

bench: all
	python3 -I bench/bench.py
	python3 -I bench/bench_accept.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench clean
