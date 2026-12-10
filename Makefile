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

# Perf Lab 2（lower_bound 快路径）：-O3 + 本机架构，AVX2 路径在源码内有标量回退
LB_ARCH ?= -march=native
LB_CFLAGS := -D_POSIX_C_SOURCE=200809L -std=c11 -Wall -Wextra -O3 $(LB_ARCH) -Iinclude -fPIC $(SAN)

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 \
     build/$(MODE)/liblb.so build/$(MODE)/test_lb \
     build/$(MODE)/lb_kernel_bench build/$(MODE)/heap_check_lb

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o
	$(CC) -shared $< $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o $(LDFLAGS) -o $@

# ---- Perf Lab 2：lower_bound ----
build/$(MODE)/lb_fast.o: src/lb_fast.c include/lb_fast.h | build/$(MODE)
	$(CC) $(LB_CFLAGS) -c $< -o $@

build/$(MODE)/liblb.so: build/$(MODE)/lb_fast.o
	$(CC) -shared $< $(LDFLAGS) -o $@

build/$(MODE)/test_lb: tests/test_lb.c build/$(MODE)/lb_fast.o | build/$(MODE)
	$(CC) $(LB_CFLAGS) $< build/$(MODE)/lb_fast.o $(LDFLAGS) -o $@

build/$(MODE)/lb_kernel_bench: bench/lb_kernel_bench.c build/$(MODE)/lb_fast.o | build/$(MODE)
	$(CC) $(LB_CFLAGS) $< build/$(MODE)/lb_fast.o $(LDFLAGS) -o $@

build/$(MODE)/heap_check_lb: tests/heap_check_lb.c build/$(MODE)/lb_fast.o | build/$(MODE)
	$(CC) $(LB_CFLAGS) $< build/$(MODE)/lb_fast.o -ldl $(LDFLAGS) -o $@

test: all
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_lb
ifeq ($(MODE),plain)
	# malloc 插桩与 ASan 分配器冲突；Python 经 ctypes 加载，ASan 运行时无法注入未插桩 python
	./build/$(MODE)/heap_check_lb
	python3 -I tests/test_lb_py.py
	python3 -I tests/marshal_check_lb.py
	python3 -I tests/test_lb_server.py
endif

test-lb: all
	./build/$(MODE)/test_lb
ifeq ($(MODE),plain)
	./build/$(MODE)/heap_check_lb
	python3 -I tests/test_lb_py.py
	python3 -I tests/marshal_check_lb.py
	python3 -I tests/test_lb_server.py
endif

bench: all
	python3 bench/bench.py
	python3 -I bench/bench_accept_lb.py

bench-lb: all
	./build/$(MODE)/lb_kernel_bench
	python3 -I bench/bench_baseline.py
	python3 -I bench/bench_accept_lb.py
	python3 -I bench/scale_sweep_lb.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test test-lb bench bench-lb clean
