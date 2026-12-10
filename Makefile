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
PY ?= python3 -I

PERF_OBJ := build/$(MODE)/perf1.o
FAST_OBJ := build/$(MODE)/p1_fast_sort.o

all: build/$(MODE)/libperf1.so build/$(MODE)/test_perf1 \
     build/$(MODE)/test_fast_sort build/$(MODE)/heap_check_sort

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

# 高速排序内核：在全局 -O2 之上提到 -O3、关闭严格别名、按本机指令集调优
# （验收与评测都在本机 WSL2 / Ryzen 9700X 上进行）。
$(FAST_OBJ): src/p1_fast_sort.c include/p1_fast_sort.h | build/$(MODE)
	$(CC) $(CFLAGS) -O3 -march=native -fno-strict-aliasing -c $< -o $@

build/$(MODE)/libperf1.so: $(PERF_OBJ) $(FAST_OBJ)
	$(CC) -shared $^ $(LDFLAGS) -o $@

build/$(MODE)/test_perf1: tests/test_perf1.c $(PERF_OBJ) | build/$(MODE)
	$(CC) $(CFLAGS) $< $(PERF_OBJ) $(LDFLAGS) -o $@

build/$(MODE)/test_fast_sort: tests/test_fast_sort.c $(FAST_OBJ) \
		include/p1_fast_sort.h | build/$(MODE)
	$(CC) $(CFLAGS) $< $(FAST_OBJ) $(LDFLAGS) -o $@

# malloc 插桩堆占用检查需要 -ldl 取真实 malloc/free。
build/$(MODE)/heap_check_sort: tests/heap_check_sort.c $(FAST_OBJ) \
		include/p1_fast_sort.h | build/$(MODE)
	$(CC) $(CFLAGS) $< $(FAST_OBJ) -ldl $(LDFLAGS) -o $@

# ---- 权威验收：C 口径（断言 + 计时 + 对拍 + 加速比） ----
ACCEPT_DIR := build/accept
ACCEPT_BIN := $(ACCEPT_DIR)/accept_sort

$(ACCEPT_DIR):
	mkdir -p $@

$(ACCEPT_BIN): bench/accept_sort.c src/p1_fast_sort.c src/perf1.c \
		include/p1_fast_sort.h include/perf1.h | $(ACCEPT_DIR)
	$(CC) -D_POSIX_C_SOURCE=200809L -std=c11 -Wall -Wextra -Iinclude \
	      -O3 -march=native -fno-strict-aliasing -g \
	      bench/accept_sort.c src/p1_fast_sort.c src/perf1.c -o $@

test: all
	./build/$(MODE)/test_perf1
	./build/$(MODE)/test_fast_sort
ifeq ($(MODE),plain)
	# malloc 插桩与 ASan 分配器冲突，堆检查只在 plain 跑；
	# ASan 运行时无法注入未插桩的 python，Python 闭环测试也只在 plain 跑。
	./build/$(MODE)/heap_check_sort
	$(PY) tests/test_sort_py.py
	$(PY) tests/marshal_check_sort.py
	$(PY) tests/test_server_sort.py
endif

bench: all
	python3 bench/bench.py
	$(PY) bench/accept_sort.py

# 六条硬指标的权威验收：C 断言 + 堆插桩 + Python/ctypes 交叉口径，
# 结果写入 artifacts/acceptance_sort.json；任一不过退出码非 0。
accept: $(ACCEPT_BIN) all
	$(ACCEPT_BIN)
	./build/$(MODE)/heap_check_sort
	$(PY) bench/accept_sort.py

accept-c: $(ACCEPT_BIN)
	$(ACCEPT_BIN)

accept-py: all
	$(PY) bench/accept_sort.py

scale-sweep: all
	$(PY) bench/scale_sweep_sort.py

serve: all
	$(PY) bench/run_sort_server.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench accept accept-c accept-py scale-sweep serve clean
