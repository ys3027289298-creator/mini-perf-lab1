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

OBJS := build/$(MODE)/perf1.o build/$(MODE)/nextperm_fast.o

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 build/$(MODE)/test_nextperm

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/nextperm_fast.o: src/nextperm_fast.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: $(OBJS)
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c $(OBJS) | build/$(MODE)
	$(CC) $(CFLAGS) $< $(OBJS) $(LDFLAGS) -o $@

build/$(MODE)/test_nextperm: tests/test_nextperm.c $(OBJS) | build/$(MODE)
	$(CC) $(CFLAGS) $< $(OBJS) $(LDFLAGS) -o $@

build/$(MODE)/nextperm_bench: bench/nextperm_bench.c build/$(MODE)/nextperm_fast.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/nextperm_fast.o $(LDFLAGS) -o $@

test: all
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_nextperm

bench: all build/$(MODE)/nextperm_bench
	python3 bench/bench.py
	./build/$(MODE)/nextperm_bench
	python3 -I bench/bench_nextperm.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench clean
