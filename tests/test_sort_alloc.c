/* 堆峰值核查（链接时加 -Wl,--wrap=malloc -Wl,--wrap=free 生效）：
 *
 *   - 只统计 p1_sort_fast 排序调用期间的原生堆行为；输入数组在调用外分配，不计入；
 *   - 记录任意时刻存活字节的峰值，必须 <= 500 KiB（需求第 5 条）；
 *   - 排序结束后所有排序内分配都应归还（live 回到 0）；
 *   - 注入缓冲版本 p1_sort_fast_with 在排序内一次都不该 malloc。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include "perf1_sort_fast.h"

void *__real_malloc(size_t);
void __real_free(void *);

typedef struct {
    size_t sz;
} Hdr;

static size_t g_live = 0;
static size_t g_peak = 0;
static size_t g_allocs = 0;

void *__wrap_malloc(size_t z) {
    void *raw = __real_malloc(z + sizeof(Hdr));
    if (!raw) return NULL;
    Hdr *h = (Hdr *)raw;
    h->sz = z;
    g_live += z;
    g_allocs++;
    if (g_live > g_peak) g_peak = g_live;
    return (char *)raw + sizeof(Hdr);
}

void __wrap_free(void *p) {
    if (!p) return;
    char *raw = (char *)p - sizeof(Hdr);
    Hdr *h = (Hdr *)raw;
    g_live -= h->sz;
    __real_free(raw);
}

static int cmp_int(const void *x, const void *y) {
    int u = *(const int *)x, v = *(const int *)y;
    return (u > v) - (u < v);
}

static unsigned rng_state;
static int rnd(void) {
    rng_state = rng_state * 1103515245u + 12345u;
    return (int)((rng_state >> 8) & 0x7fffffff) - 0x3fffffff;
}

#define LIMIT (500u * 1024u)

static int fails = 0;

static void check_n(size_t n) {
    int *a = malloc((n ? n : 1) * sizeof(int));
    int *ref = malloc((n ? n : 1) * sizeof(int));
    rng_state = 20261211;
    for (size_t i = 0; i < n; i++) {
        a[i] = rnd();
        ref[i] = a[i];
    }
    qsort(ref, n, sizeof(int), cmp_int);

    /* 自管理入口：测量排序期间峰值 */
    g_live = g_peak = g_allocs = 0;
    p1_sort_fast(a, n);
    if (memcmp(a, ref, n * sizeof(int)) != 0) {
        printf("[FAIL] n=%zu 结果错误\n", n);
        fails++;
    }
    if (g_peak > LIMIT) {
        printf("[FAIL] n=%zu 堆峰值 %zu B (%.1f KiB) 超过 %u B (500 KiB)\n",
               n, g_peak, g_peak / 1024.0, LIMIT);
        fails++;
    }
    if (g_live != 0) {
        printf("[FAIL] n=%zu 排序后仍有 %zu B 未归还\n", n, g_live);
        fails++;
    }

    /* 注入缓冲入口：排序内零分配 */
    size_t cap = n < SORT_FAST_SCRATCH_CAP ? n : SORT_FAST_SCRATCH_CAP;
    int *scratch = malloc((cap ? cap : 1) * sizeof(int));
    g_live = g_peak = g_allocs = 0;
    p1_sort_fast_with(a, n, scratch, cap);
    if (g_allocs != 0) {
        printf("[FAIL] n=%zu 注入缓冲版本排序内出现 %zu 次 malloc（期望 0）\n", n, g_allocs);
        fails++;
    }
    if (memcmp(a, ref, n * sizeof(int)) != 0) {
        printf("[FAIL] n=%zu 注入缓冲版本结果错误\n", n);
        fails++;
    }
    free(scratch);
    free(a);
    free(ref);
}

int main(void) {
    setbuf(stdout, NULL);
    size_t sizes[] = {1, 2, 100, 1500, 3000, 80000, 80001, 120000, 160000};
    for (size_t i = 0; i < sizeof(sizes) / sizeof(sizes[0]); i++)
        check_n(sizes[i]);

    if (fails == 0)
        printf("test_sort_alloc: ALL PASS (排序期间堆峰值始终 <= 500 KiB)\n");
    return fails ? 1 : 0;
}
