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

PYTEST ?= python3 -I

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 build/$(MODE)/test_shuffle_fast

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c include/perf1.h | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/p1_shuffle_fast.o: src/p1_shuffle_fast.c include/p1_shuffle_fast.h | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o build/$(MODE)/p1_shuffle_fast.o
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o $(LDFLAGS) -o $@

build/$(MODE)/test_shuffle_fast: tests/test_shuffle_fast.c build/$(MODE)/p1_shuffle_fast.o \
		include/p1_shuffle_fast.h | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/p1_shuffle_fast.o $(LDFLAGS) -o $@

test: all
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_shuffle_fast
ifeq ($(MODE),plain)
	# Python 经 ctypes 加载 .so；ASan 运行时无法注入未插桩的 python，故 Python 测试只在 plain 跑
	$(PYTEST) tests/test_shuffle.py
	$(PYTEST) tests/marshal_check.py
	$(PYTEST) tests/test_shuffle_server.py
endif

bench: all
	python3 bench/bench.py
	python3 -I bench/bench_shuffle.py --check
	python3 -I bench/scale_sweep.py --check

bench-shuffle: all
	python3 -I bench/bench_shuffle.py --check
	python3 -I bench/scale_sweep.py

server: all
	python3 -I bench/run_server.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench bench-shuffle server clean
