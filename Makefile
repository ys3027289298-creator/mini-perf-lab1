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

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 \
     build/$(MODE)/test_rotate build/$(MODE)/heap_check_rotate

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/rotate_fast.o: src/rotate_fast.c include/rotate_fast.h | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o build/$(MODE)/rotate_fast.o
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o $(LDFLAGS) -o $@

build/$(MODE)/test_rotate: tests/test_rotate.c build/$(MODE)/rotate_fast.o \
		build/$(MODE)/perf1.o include/rotate_fast.h | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/rotate_fast.o build/$(MODE)/perf1.o \
		$(LDFLAGS) -o $@

build/$(MODE)/heap_check_rotate: tests/heap_check_rotate.c build/$(MODE)/rotate_fast.o \
		include/rotate_fast.h | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/rotate_fast.o -ldl $(LDFLAGS) -o $@

test: all
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_rotate
ifeq ($(MODE),plain)
	# malloc 插桩与 ASan 分配器冲突，堆占用检查只在 plain 模式运行
	./build/$(MODE)/heap_check_rotate
	# Python 经 ctypes 加载 .so；ASan 运行时无法注入未插桩的 python，故 Python 测试只在 plain 跑
	$(PYTEST) tests/test_rotate_py.py
	$(PYTEST) tests/marshal_check_rotate.py
	$(PYTEST) tests/test_server_rotate.py
endif

# 旋转专项验收：逐条对照需求（5us / 10ms@1M / 1s@1e8 / 千倍加速 / 边界 / 封送 / 堆）
bench: all
	python3 bench/bench.py
	$(PYTEST) bench/bench_accept_rotate.py

bench-rotate: all
	$(PYTEST) bench/bench_accept_rotate.py

scale-sweep: all
	$(PYTEST) bench/scale_sweep_rotate.py

serve: all
	$(PYTEST) bench/run_rotate_server.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench bench-rotate scale-sweep serve clean
