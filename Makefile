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

# 缺数快内核：-O3；SIMD 宽度由源码里的函数级 target 属性决定，
# 运行时分派（AVX-512F / AVX2 / 标量），不依赖 -march=native，保持可移植。
MISSING_CFLAGS := -D_POSIX_C_SOURCE=200809L -std=c11 -Wall -Wextra -O3 -Iinclude -fPIC $(SAN)

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 \
     build/$(MODE)/test_missing build/$(MODE)/missing_bench

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c include/perf1.h include/missing_fast.h | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/missing_fast.o: src/missing_fast.c include/missing_fast.h | build/$(MODE)
	$(CC) $(MISSING_CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o build/$(MODE)/missing_fast.o
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o build/$(MODE)/missing_fast.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o build/$(MODE)/missing_fast.o $(LDFLAGS) -o $@

build/$(MODE)/test_missing: tests/test_missing.c build/$(MODE)/perf1.o build/$(MODE)/missing_fast.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o build/$(MODE)/missing_fast.o $(LDFLAGS) -o $@

build/$(MODE)/missing_bench: bench/missing_bench.c build/$(MODE)/perf1.o build/$(MODE)/missing_fast.o | build/$(MODE)
	$(CC) $(MISSING_CFLAGS) $< build/$(MODE)/perf1.o build/$(MODE)/missing_fast.o $(LDFLAGS) -o $@

test: all
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_missing
ifeq ($(MODE),plain)
	python3 -I tests/test_missing.py
endif

test-missing: all
	./build/$(MODE)/test_missing
ifeq ($(MODE),plain)
	python3 -I tests/test_missing.py
endif

bench: all
	python3 bench/bench.py
	./build/$(MODE)/missing_bench
	python3 -I bench/bench_missing.py

bench-missing: all
	./build/$(MODE)/missing_bench
	python3 -I bench/bench_missing.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test test-missing bench bench-missing clean
