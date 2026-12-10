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

build/$(MODE)/libperf1.so: build/$(MODE)/perf1.o
	$(CC) -shared $< $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o $(LDFLAGS) -o $@

# 插桩版：把 perf1.c 直接链进可执行文件，malloc 钩子才能抓到库内分配
build/$(MODE)/heap_check: tests/heap_check.c src/perf1.c | build/$(MODE)
	$(CC) -D_GNU_SOURCE -std=c11 -Wall -Wextra -Iinclude -g -O2 $(SAN) \
		$^ -ldl $(LDFLAGS) -o $@

# 10 亿条单独编：数据本身 4 GB，不和其它测试一起跑
build/scale_billion: bench/scale_billion.c src/perf1.c | build/$(MODE)
	$(CC) -std=c11 -Wall -Wextra -Iinclude -g -O2 $^ -o $@

test: all build/$(MODE)/heap_check
	./build/$(MODE)/test_perf1
	./build/$(MODE)/heap_check
	python3 -I tests/test_split.py
	python3 -I tests/test_server.py

bench: all
	python3 bench/bench.py
	python3 -I bench/bench_split.py

# 单独跑：约 13 秒、峰值内存约 3.9 GB
billion: build/scale_billion
	./build/scale_billion

serve: all
	python3 -I bench/run_server.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench billion serve clean
