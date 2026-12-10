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

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 build/$(MODE)/test_sort_fast build/$(MODE)/test_sort_alloc

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/perf1_sort_fast.o: src/perf1_sort_fast.c include/perf1_sort_fast.h | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o build/$(MODE)/perf1_sort_fast.o
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o $(LDFLAGS) -o $@

build/$(MODE)/test_sort_fast: tests/test_sort_fast.c build/$(MODE)/perf1_sort_fast.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1_sort_fast.o $(LDFLAGS) -o $@

# 堆峰值核查：拦截 malloc/free，故单独链接 --wrap
build/$(MODE)/test_sort_alloc: tests/test_sort_alloc.c build/$(MODE)/perf1_sort_fast.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1_sort_fast.o $(LDFLAGS) -Wl,--wrap=malloc -Wl,--wrap=free -o $@

test: all
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_sort_fast
	./build/$(MODE)/test_sort_alloc
	python3 -I tests/test_sort_fast.py

bench: all
	python3 bench/bench.py

bench-sort: all
	python3 -I bench/bench_sort.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench bench-sort clean
