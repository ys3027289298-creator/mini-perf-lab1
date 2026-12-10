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

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 build/$(MODE)/test_merge_fast build/$(MODE)/test_merge_par build/$(MODE)/merge_alloc_check

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/p1_merge_fast.o: src/p1_merge_fast.c include/p1_merge_fast.h | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/p1_merge_par.o: src/p1_merge_par.c include/p1_merge_par.h include/p1_merge_fast.h | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o build/$(MODE)/p1_merge_fast.o build/$(MODE)/p1_merge_par.o
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o build/$(MODE)/p1_merge_fast.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o build/$(MODE)/p1_merge_fast.o $(LDFLAGS) -o $@

build/$(MODE)/test_merge_fast: tests/test_merge_fast.c build/$(MODE)/p1_merge_fast.o build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/p1_merge_fast.o build/$(MODE)/perf1.o $(LDFLAGS) -o $@

build/$(MODE)/merge_alloc_check: tests/merge_alloc_check.c build/$(MODE)/p1_merge_fast.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/p1_merge_fast.o -Wl,--wrap=malloc -Wl,--wrap=calloc -Wl,--wrap=free $(LDFLAGS) -o $@

build/$(MODE)/test_merge_par: tests/test_merge_par.c build/$(MODE)/p1_merge_fast.o build/$(MODE)/p1_merge_par.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/p1_merge_fast.o build/$(MODE)/p1_merge_par.o $(LDFLAGS) -o $@

test: all
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_merge_fast
	./build/$(MODE)/test_merge_par
ifeq ($(MODE),plain)
	# malloc 插桩与 ASan 分配器冲突，堆占用核查只在 plain 模式跑
	./build/$(MODE)/merge_alloc_check
	# Python 经 ctypes 加载 .so，ASan 运行时无法注入未插桩的 python
	python3 -I tests/test_merge_py.py
	python3 -I tests/test_merge_server.py
endif

bench: all
	python3 -I bench/bench.py
	python3 -I bench/bench_merge.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench clean
