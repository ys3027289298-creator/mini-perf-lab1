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

FAST_OBJ := build/$(MODE)/p1_fast.o
PERF_OBJ := build/$(MODE)/perf1.o

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 build/$(MODE)/test_fast

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

# 高速排序核心：在全局 -O2 基础上提到 -O3、关闭严格别名、按本机指令集调优
# （验收与评测都在本机 WSL2 / Ryzen 9700X 上进行）
$(FAST_OBJ): src/p1_fast.c include/p1_fast.h | build/$(MODE)
	$(CC) $(CFLAGS) -O3 -march=native -fno-strict-aliasing -c $< -o $@

build/$(MODE)/libperf1.so: $(PERF_OBJ) $(FAST_OBJ)
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c $(PERF_OBJ) | build/$(MODE)
	$(CC) $(CFLAGS) $< $(PERF_OBJ) $(LDFLAGS) -o $@

build/$(MODE)/test_fast: tests/test_fast.c $(FAST_OBJ) | build/$(MODE)
	$(CC) $(CFLAGS) $< $(FAST_OBJ) $(LDFLAGS) -o $@

test: all
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_fast

bench: all
	python3 bench/bench.py

# ---- perf lab 2：五条硬指标验收 ----
ACCEPT_DIR := build/accept
ACCEPT_BIN := $(ACCEPT_DIR)/accept

$(ACCEPT_DIR):
	mkdir -p $@

# 权威五门：C 口径 + malloc 堆插桩；用本机原生指令集优化计时
$(ACCEPT_BIN): bench/accept.c src/p1_fast.c include/p1_fast.h | $(ACCEPT_DIR)
	$(CC) -D_POSIX_C_SOURCE=200809L -std=c11 -Wall -Wextra -Iinclude \
	      -O3 -march=native -fno-strict-aliasing -g \
	      bench/accept.c src/p1_fast.c -ldl -o $@

accept: $(ACCEPT_BIN) all
	$(ACCEPT_BIN)

# Python/ctypes 零拷贝交叉验收（门 1/2/3/4；门 5 看 C 插桩）
accept-py: all
	python3 -I bench/accept.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench accept accept-py clean
