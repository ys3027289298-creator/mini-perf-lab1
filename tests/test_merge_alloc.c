/* 归并排序的堆行为核查：拦截 malloc/free，验证
 *   - 整次排序只分配一次
 *   - 任意时刻只有一块额外缓冲存活
 *   - 最大那块与输入等大（n * sizeof(int)）
 *   - 排序结束后全部归还
 * 链接时用 -Wl,--wrap=malloc -Wl,--wrap=free 生效。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "perf1.h"

void *__real_malloc(size_t);
void __real_free(void *);

static size_t g_allocs = 0;   /* 累计分配次数 */
static size_t g_live = 0;     /* 当前存活块数 */
static size_t g_live_max = 0; /* 存活块数峰值 */
static size_t g_max_sz = 0;   /* 最大单块字节数 */

void *__wrap_malloc(size_t sz) {
    g_allocs++;
    g_live++;
    if (g_live > g_live_max) g_live_max = g_live;
    if (sz > g_max_sz) g_max_sz = sz;
    return __real_malloc(sz);
}

void __wrap_free(void *p) {
    if (p) g_live--;
    __real_free(p);
}

static int cmp_int(const void *a, const void *b) {
    int x = *(const int *)a, y = *(const int *)b;
    return (x > y) - (x < y);
}

static int check_n(size_t n) {
    int *a = (int *)malloc(n * sizeof(int));
    int *ref = (int *)malloc(n * sizeof(int));
    if (!a || !ref) return 1;
    for (size_t i = 0; i < n; i++) a[i] = (int)((i * 37 + n) % 1000) - 500;
    memcpy(ref, a, n * sizeof(int));
    qsort(ref, n, sizeof(int), cmp_int);

    /* 只统计排序期间的堆行为 */
    g_allocs = g_live = g_live_max = g_max_sz = 0;
    p1_merge_sort(a, n);

    /* n < 2 时无需缓冲，一次都不该分配；否则必须恰好一块 */
    size_t want = (n < 2) ? 0 : 1;
    int fails = 0;
    if (memcmp(a, ref, n * sizeof(int)) != 0) { printf("n=%zu: 结果与升序不一致\n", n); fails++; }
    if (g_allocs != want)   { printf("n=%zu: 分配次数 %zu，期望 %zu\n", n, g_allocs, want); fails++; }
    if (g_live_max != want) { printf("n=%zu: 同时存活缓冲 %zu 块，期望 %zu\n", n, g_live_max, want); fails++; }
    if (g_max_sz != (want ? n * sizeof(int) : 0)) { printf("n=%zu: 最大块 %zu 字节，期望 %zu\n", n, g_max_sz, want ? n * sizeof(int) : 0); fails++; }
    if (g_live != 0)     { printf("n=%zu: 排序后仍有 %zu 块未归还\n", n, g_live); fails++; }

    free(a);
    free(ref);
    return fails;
}

int main(void) {
    setbuf(stdout, NULL);
    int fails = 0;
    size_t sizes[] = {1, 2, 3, 64, 2000, 20000};
    for (size_t i = 0; i < sizeof(sizes) / sizeof(sizes[0]); i++)
        fails += check_n(sizes[i]);
    printf("merge alloc check fails=%d\n", fails);
    return fails ? 1 : 0;
}
