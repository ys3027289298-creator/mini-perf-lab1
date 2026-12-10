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

PERF_OBJ := build/$(MODE)/perf1.o
RS_OBJ   := build/$(MODE)/p1_rs.o

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 build/$(MODE)/test_rs

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

# 区间和前缀热路径：在全局 -O2 之上提到 -O3、按本机指令集调优、
# 关闭严格别名（前缀/数组通过 int64* 与 int* 访问，明确不做别名假设）。
# 验收与评测都在本机 WSL2 / Ryzen 9700X 上进行；asan 模式仍带消毒参数。
$(RS_OBJ): src/p1_rs.c include/p1_rs.h | build/$(MODE)
	$(CC) $(CFLAGS) -O3 -march=native -fno-strict-aliasing -c $< -o $@

build/$(MODE)/libperf1.so: $(PERF_OBJ) $(RS_OBJ)
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c $(PERF_OBJ) | build/$(MODE)
	$(CC) $(CFLAGS) $< $(PERF_OBJ) $(LDFLAGS) -o $@

build/$(MODE)/test_rs: tests/test_rs.c $(RS_OBJ) $(PERF_OBJ) | build/$(MODE)
	$(CC) $(CFLAGS) $< $(RS_OBJ) $(PERF_OBJ) $(LDFLAGS) -o $@

# ---- 区间和专题：C 权威性能闸门（bench/bench_rs.c）----
ACCEPT_DIR := build/accept
BENCH_RS := $(ACCEPT_DIR)/bench_rs

$(ACCEPT_DIR):
	mkdir -p $@

$(BENCH_RS): bench/bench_rs.c src/p1_rs.c src/perf1.c include/p1_rs.h include/perf1.h | $(ACCEPT_DIR)
	$(CC) -D_POSIX_C_SOURCE=200809L -std=c11 -Wall -Wextra -Iinclude \
	      -O3 -march=native -fno-strict-aliasing -g \
	      bench/bench_rs.c src/p1_rs.c src/perf1.c -o $@

test: all
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_rs
	python3 -I tests/test_rs.py

bench: all
	python3 bench/bench.py
	$(MAKE) $(BENCH_RS)
	python3 -I bench/bench_rs.py

bench-rs: $(BENCH_RS) all
	python3 -I bench/bench_rs.py

accept-bin: $(BENCH_RS)

accept: all $(BENCH_RS)
	bash acceptance/run_acceptance.sh

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench bench-rs accept-bin accept clean
