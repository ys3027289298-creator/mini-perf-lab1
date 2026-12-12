CC ?= gcc
BASE ?= -D_POSIX_C_SOURCE=200809L -std=c11 -Wall -Wextra -Iinclude -g -O2 -MMD -fPIC
MODE ?= plain
ifeq ($(MODE),asan)
SAN := -fsanitize=address,undefined -fno-omit-frame-pointer
else
SAN :=
endif
CFLAGS := $(BASE) $(SAN)
LDFLAGS := $(SAN) -pthread

# keysort 快内核：-O3 + 本机调优 + pthread；代码本身保持可移植 C11。
KEY_CFLAGS := -D_POSIX_C_SOURCE=200809L -std=c11 -Wall -Wextra -O3 -march=native \
              -Iinclude -fPIC -pthread $(SAN)

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 build/$(MODE)/test_keysort build/$(MODE)/accept_keysort

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c include/perf1.h include/keysort_fast.h | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/keysort_fast.o: src/keysort_fast.c include/keysort_fast.h | build/$(MODE)
	$(CC) $(KEY_CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o build/$(MODE)/keysort_fast.o
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o build/$(MODE)/keysort_fast.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o build/$(MODE)/keysort_fast.o $(LDFLAGS) -o $@

build/$(MODE)/test_keysort: tests/test_keysort.c build/$(MODE)/keysort_fast.o | build/$(MODE)
	$(CC) $(KEY_CFLAGS) $< build/$(MODE)/keysort_fast.o $(LDFLAGS) -o $@

build/$(MODE)/accept_keysort: tests/accept_keysort.c build/$(MODE)/perf1.o build/$(MODE)/keysort_fast.o | build/$(MODE)
	$(CC) $(KEY_CFLAGS) $< build/$(MODE)/perf1.o build/$(MODE)/keysort_fast.o $(LDFLAGS) -o $@

# 常规测试：原有六十余例 + keysort 契约/对拍。ASan 模式下跳过带 21M
# 计时门槛的验收程序（插桩会改变耗时，门槛只在 plain 构建下判定）。
test: all
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_keysort
ifneq ($(MODE),asan)
	./build/$(MODE)/accept_keysort
endif

test-keysort: all
	./build/$(MODE)/test_keysort

accept: all
	./build/$(MODE)/accept_keysort

bench: all
	python3 bench/bench.py
	python3 -I bench/bench_keysort.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test test-keysort accept bench clean
