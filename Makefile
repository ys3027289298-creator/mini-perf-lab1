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

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 \
     build/$(MODE)/test_dedup build/$(MODE)/bench_dedup

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c include/perf1.h include/dedup_fast.h | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/dedup_fast.o: src/dedup_fast.c include/dedup_fast.h | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o build/$(MODE)/dedup_fast.o
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o build/$(MODE)/dedup_fast.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o build/$(MODE)/dedup_fast.o $(LDFLAGS) -o $@

build/$(MODE)/test_dedup: tests/test_dedup.c build/$(MODE)/dedup_fast.o build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/dedup_fast.o build/$(MODE)/perf1.o $(LDFLAGS) -o $@

build/$(MODE)/bench_dedup: bench/bench_dedup.c build/$(MODE)/dedup_fast.o build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/dedup_fast.o build/$(MODE)/perf1.o $(LDFLAGS) -o $@

test: all
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_dedup
ifeq ($(MODE),plain)
	python3 -I tests/test_dedup.py
endif

bench: all
	python3 bench/bench.py
	./build/$(MODE)/bench_dedup
	python3 -I bench/bench_dedup.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench clean
