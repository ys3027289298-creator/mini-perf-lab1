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

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 build/$(MODE)/ub_bench

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o
	$(CC) -shared $< $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o $(LDFLAGS) -o $@

# 堆申请计数靠 ld --wrap 拦截 malloc/calloc/realloc
build/$(MODE)/ub_bench: bench/ub_bench.c build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o $(LDFLAGS) \
		-Wl,--wrap=malloc -Wl,--wrap=calloc -Wl,--wrap=realloc -o $@

test: all
	./build/$(MODE)/test_perf1

bench: all
	python3 bench/bench.py

# 周四验收线：逐条核对 ub_bench 输出与 Python 端封送/正确性
accept: all
	python3 bench/accept_upper_bound.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench clean
