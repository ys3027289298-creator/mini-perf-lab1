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

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/diff_fast.o: src/diff_fast.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o build/$(MODE)/diff_fast.o
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o build/$(MODE)/diff_fast.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o build/$(MODE)/diff_fast.o $(LDFLAGS) -o $@

build/$(MODE)/test_diff: tests/test_diff.c build/$(MODE)/diff_fast.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/diff_fast.o $(LDFLAGS) -o $@

test: all build/$(MODE)/test_diff
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_diff

test-diff: build/$(MODE)/test_diff
	./build/$(MODE)/test_diff
	python3 -I tests/test_diff.py

bench: all
	python3 bench/bench.py

bench-diff: all
	python3 -I bench/bench_diff.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench clean
