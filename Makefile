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
LDLIBS := -ldl

LIB := build/$(MODE)/libperf1.so
TEST_PERF1 := build/$(MODE)/test_perf1
TEST_KTH := build/$(MODE)/test_kth
ACCEPT_KTH := build/$(MODE)/accept_kth

all: $(LIB) $(TEST_PERF1) $(TEST_KTH)

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf1.o: src/perf1.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/kth.o: src/kth.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

$(LIB): build/$(MODE)/perf1.o build/$(MODE)/kth.o
	$(CC) -shared build/$(MODE)/perf1.o build/$(MODE)/kth.o $(LDFLAGS) -o $@

$(TEST_PERF1): tests/test_perf1.c build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf1.o $(LDFLAGS) -o $@

$(TEST_KTH): tests/test_kth.c build/$(MODE)/kth.o build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/kth.o build/$(MODE)/perf1.o $(LDFLAGS) -o $@

$(ACCEPT_KTH): bench/accept.c build/$(MODE)/kth.o build/$(MODE)/perf1.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/kth.o build/$(MODE)/perf1.o $(LDFLAGS) $(LDLIBS) -o $@

test: all
	./$(TEST_PERF1)
	./$(TEST_KTH)
	$(MAKE) test-py

# Python 测试始终用不带 sanitizer 的 plain 库（ctypes dlopen ASan 库会有
# runtime 先后问题）；递归以 MODE=plain 构建 build/plain/libperf1.so。
test-py:
	$(MAKE) -s build/plain/libperf1.so MODE=plain
	python3 -m unittest discover -s tests -p 'test_*.py' -v

accept: $(ACCEPT_KTH)
	./$(ACCEPT_KTH)

bench: all
	python3 bench/bench.py

bench-kth: all
	python3 bench/bench_kth.py

seed-db: all
	python3 -m server.seed

serve: all
	python3 -m server.kth_server

clean:
	rm -rf build

clean-db:
	rm -rf data/perf_lab.db

-include $(wildcard build/*/*.d)

.PHONY: all test test-py accept bench bench-kth seed-db serve clean clean-db
