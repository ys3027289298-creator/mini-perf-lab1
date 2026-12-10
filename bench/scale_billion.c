/* 10 亿条分割基准：单独编译、单独运行。
 *
 * 需求：10 亿条 ≤ 15 s。测量含一次性生成随机数据（用 mmap 拿页对齐的大块），
 * 分割本身原地进行、不额外分配，所以峰值内存 ≈ 输入 4 GB。
 *
 * 编译：gcc -O2 -std=c11 -Iinclude bench/scale_billion.c src/perf1.c -o scale_billion
 * 运行：./scale_billion [n]     （默认 1_000_000_000）
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <time.h>
#include <sys/mman.h>
#include "perf1.h"

static double now_s(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec + (double)t.tv_nsec / 1e9;
}

static uint64_t rs = 88172645463325252ull;
static uint32_t xorshift32(void) {
    rs ^= rs << 13;
    rs ^= rs >> 7;
    rs ^= rs << 17;
    return (uint32_t)(rs >> 32);
}

int main(int argc, char **argv) {
    size_t n = argc > 1 ? (size_t)strtoull(argv[1], NULL, 10) : 1000000000ull;
    size_t bytes = n * sizeof(int);
    int *a = mmap(NULL, bytes, PROT_READ | PROT_WRITE,
                  MAP_PRIVATE | MAP_ANONYMOUS | MAP_POPULATE, -1, 0);
    if (a == MAP_FAILED) {
        fprintf(stderr, "mmap %zu 字节失败\n", bytes);
        return 1;
    }
    printf("n=%zu（%.2f GB），生成数据…\n", n, (double)bytes / 1e9);
    fflush(stdout);
    for (size_t i = 0; i < n; i++) a[i] = (int)xorshift32();

    double t0 = now_s();
    size_t nless = p1_partition_fast(a, n, 0);
    double t1 = now_s();
    double secs = t1 - t0;

    /* 后置条件 + 逐元素计数 */
    size_t count = 0, bad = 0;
    for (size_t i = 0; i < n; i++) {
        count += (a[i] < 0);
        if (i < nless && a[i] >= 0) bad++;
        if (i >= nless && a[i] < 0) bad++;
    }
    int ok = (nless == count) && (bad == 0);
    printf("分割 %.3f s（%.3f ns/元素）；nless=%zu 逐元素计数=%zu 违例=%zu  %s\n",
           secs, secs * 1e9 / (double)n, nless, count, bad, ok ? "✓" : "✗");
    printf("预算 15 s：%s\n", secs <= 15.0 ? "达标 ✓" : "超时 ✗");
    munmap(a, bytes);
    return (ok && secs <= 15.0) ? 0 : 1;
}
