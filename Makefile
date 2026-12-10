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

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 build/$(MODE)/test_fast build/$(MODE)/bench_heap

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/perf1_fast.o: src/perf1_fast.c include/perf1_fast.h | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o build/$(MODE)/perf1_fast.o
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o $(LDFLAGS) -o $@

build/$(MODE)/test_fast: tests/test_fast.c build/$(MODE)/perf1_fast.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1_fast.o $(LDFLAGS) -o $@

build/$(MODE)/bench_heap: bench/bench_heap.c build/$(MODE)/perf1_fast.o | build/$(MODE)
	$(CC) $(CFLAGS) -Iinclude $< build/$(MODE)/perf1_fast.o $(LDFLAGS) -ldl -o $@

test: all
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_fast
	python3 -I tests/test_sort_py.py

bench: all
	./build/$(MODE)/bench_heap
	python3 -I bench/bench_sort.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench clean
