/* 归并的堆占用核查：拦截 malloc/calloc/free，验证
 *   - 合并本身零堆分配（不随 n 增长，也不做临时缓冲）
 *   - 任意时刻不新增存活块
 *   - 两段都空时连缓冲都不申请
 * 链接时用 -Wl,--wrap=malloc -Wl,--wrap=calloc -Wl,--wrap=free 生效。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "p1_merge_fast.h"

void *__real_malloc(size_t);
void *__real_calloc(size_t, size_t);
void __real_free(void *);

static size_t g_allocs = 0;
static size_t g_live = 0;
static size_t g_live_max = 0;
static size_t g_bytes = 0;

void *__wrap_malloc(size_t sz) {
    g_allocs++;
    g_live++;
    g_bytes += sz;
    if (g_live > g_live_max) g_live_max = g_live;
    return __real_malloc(sz);
}

void *__wrap_calloc(size_t n, size_t sz) {
    g_allocs++;
    g_live++;
    g_bytes += n * sz;
    if (g_live > g_live_max) g_live_max = g_live;
    return __real_calloc(n, sz);
}

void __wrap_free(void *p) {
    if (p) g_live--;
    __real_free(p);
}

static void reset(void) {
    g_allocs = g_live = g_live_max = g_bytes = 0;
}

static int check_n(size_t na, size_t nb) {
    size_t n = na + nb;
    int *a = (int *)malloc((na ? na : 1) * sizeof(int));
    int *b = (int *)malloc((nb ? nb : 1) * sizeof(int));
    int *out = (int *)malloc((n ? n : 1) * sizeof(int));
    if (!a || !b || !out) return 1;
    for (size_t i = 0; i < na; i++) a[i] = (int)(i * 2);
    for (size_t i = 0; i < nb; i++) b[i] = (int)(i * 2 + 1);

    reset();
    p1_merge_pair(a, na, b, nb, out);
    int fails = 0;
    if (g_allocs != 0) { printf("na=%zu nb=%zu: 合并中分配了 %zu 次\n", na, nb, g_allocs); fails++; }
    if (g_live_max != 0) { printf("na=%zu nb=%zu: 合并中同时存活 %zu 块\n", na, nb, g_live_max); fails++; }
    if (g_bytes != 0) { printf("na=%zu nb=%zu: 合并中申请了 %zu 字节\n", na, nb, g_bytes); fails++; }

    /* 两段同一块缓冲时，另备一块装 2n 个元素再测 packed 入口 */
    {
        int *ab = (int *)malloc((n ? n : 1) * sizeof(int));
        if (!ab) return fails;
        memcpy(ab, a, na * sizeof(int));
        memcpy(ab + na, b, nb * sizeof(int));
        reset();
        p1_merge_packed(ab, na, nb, out);
        if (g_allocs != 0) { printf("packed na=%zu nb=%zu: 分配了 %zu 次\n", na, nb, g_allocs); fails++; }
        free(ab);
    }

    free(a); free(b); free(out);
    return fails;
}

int main(void) {
    setbuf(stdout, NULL);
    int fails = 0;
    size_t cases[][2] = {{0, 0}, {0, 1}, {1, 0}, {1, 1}, {7, 3}, {1000, 1000},
                         {4000, 1}, {1, 4000}, {100000, 100000}, {500000, 500000}};
    for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); i++)
        fails += check_n(cases[i][0], cases[i][1]);
    printf("merge alloc check fails=%d\n", fails);
    return fails ? 1 : 0;
}
