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

SRCS := $(wildcard src/*.c)
OBJS := $(patsubst src/%.c,build/$(MODE)/%.o,$(SRCS))

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/%.o: src/%.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: $(OBJS)
	$(CC) -shared $(OBJS) $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c $(OBJS) | build/$(MODE)
	$(CC) $(CFLAGS) $< $(OBJS) $(LDFLAGS) -o $@

test: all
	./build/$(MODE)/test_perf1
	python3 tests/test_dedup_fast.py

bench: all
	python3 bench/bench.py

bench-dedup: all
	python3 bench/dedup_bench.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench clean
