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

PY ?= python3

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 \
     build/$(MODE)/libfsort.so build/$(MODE)/test_fsort build/$(MODE)/heap_check

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o
	$(CC) -shared $< $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o $(LDFLAGS) -o $@

# ---- perf lab 2：服务端批处理高速排序内核 ----

build/$(MODE)/fsort.o: src/fsort.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libfsort.so: build/$(MODE)/fsort.o
	$(CC) -shared $< $(LDFLAGS) -o $@

build/$(MODE)/test_fsort: tests/test_fsort.c build/$(MODE)/fsort.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/fsort.o $(LDFLAGS) -o $@

# heap_check 直接把 fsort.c 编进二进制，配合 malloc 插桩统计排序窗口堆分配
build/$(MODE)/heap_check: tests/heap_check.c src/fsort.c | build/$(MODE)
	$(CC) $(CFLAGS) $< src/fsort.c $(LDFLAGS) -ldl -o $@

test: all
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_fsort --check
	./build/$(MODE)/heap_check

test-c: test
	./build/$(MODE)/test_fsort

test-py: all
	$(PY) -I -m unittest discover -s tests -p 'test_*.py' -v

test-all: test test-py

fsbench: all
	./build/$(MODE)/test_fsort

bench: all
	$(PY) bench/bench.py
	./build/$(MODE)/test_fsort

# 任务书逐条验收：四点规模 / 30us / 50ms / 20n 比较 / 一成堆 / 两次封送 / 落库
accept: all
	$(PY) -I bench/sort_acceptance.py

# 一键门禁：干净重建 -> 旧自检 -> 新内核 C 自检 -> 堆检查 -> Python 单测 -> 验收
verify: clean all test-py accept

serve: all
	$(PY) server/app.py

baseline: accept

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test test-c test-py test-all fsbench bench accept verify serve baseline clean
