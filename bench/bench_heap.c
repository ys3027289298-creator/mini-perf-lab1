/* 堆占用与分配次数验证：用 malloc/free/calloc 插桩统计 p1_sort_fast。
 *
 * 关注点：
 *  - 排序全程 0 次堆分配（原地，仅 256 项桶表 + O(1) 递归栈）；
 *  - 峰值额外原生内存与 n 无关（常数），因此一定 <= 输入的 10%；
 *  - 不留泄漏：结束后存活字节回到基线。
 *
 * 编译：gcc -O2 -Iinclude bench/bench_heap.c src/perf1_fast.c -ldl -o bench_heap
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <dlfcn.h>
#include "perf1_fast.h"

static long g_live = 0;     /* 当前存活字节 */
static long g_peak = 0;     /* 峰值存活字节 */
static long g_allocs = 0;   /* 分配次数 */

#define MAXBLK 8192
static void *g_blk[MAXBLK];
static size_t g_sz[MAXBLK];
static int g_nb = 0;

static void *(*real_malloc)(size_t) = NULL;
static void (*real_free)(void *) = NULL;

static void __attribute__((constructor)) init_hooks(void) {
    real_malloc = dlsym(RTLD_NEXT, "malloc");
    real_free = dlsym(RTLD_NEXT, "free");
}

void *malloc(size_t n) {
    if (!real_malloc) init_hooks();
    void *p = real_malloc(n);
    if (p && g_nb < MAXBLK) {
        g_blk[g_nb] = p; g_sz[g_nb] = n; g_nb++;
        g_live += (long)n;
        if (g_live > g_peak) g_peak = g_live;
        g_allocs++;
    }
    return p;
}

void *calloc(size_t c, size_t k) {
    size_t n = c * k;
    void *p = malloc(n);
    if (p) memset(p, 0, n);
    return p;
}

void free(void *p) {
    if (!p) return;
    if (!real_free) init_hooks();
    for (int i = g_nb - 1; i >= 0; i--) {
        if (g_blk[i] == p) {
            g_live -= (long)g_sz[i];
            g_blk[i] = g_blk[g_nb - 1];
            g_sz[i] = g_sz[g_nb - 1];
            g_nb--;
            break;
        }
    }
    real_free(p);
}

static unsigned rs = 12345u;
static unsigned xr(void) {
    unsigned x = rs; x ^= x << 13; x ^= x >> 17; x ^= x << 5; rs = x; return x;
}

int main(void) {
    setbuf(stdout, NULL);
    const size_t scales[] = {6400, 430000, 1000000, 10000000};
    int fails = 0;
    for (size_t s = 0; s < sizeof(scales) / sizeof(scales[0]); s++) {
        size_t n = scales[s];
        int *a = malloc(n * sizeof(int));
        int *ref = malloc(n * sizeof(int));
        for (size_t i = 0; i < n; i++) a[i] = (int)(xr() ^ (xr() << 11));
        memcpy(ref, a, n * sizeof(int));

        long base_allocs = g_allocs, base_peak = g_peak;
        p1_sort_fast(a, n);
        long allocs = g_allocs - base_allocs;
        long peak_growth = g_peak - base_peak;

        int ok = 1;
        for (size_t i = 1; i < n; i++) if (a[i - 1] > a[i]) { ok = 0; break; }
        printf("n=%-9zu 排序分配=%-2ld 次  峰值增量=%-4ld 字节  "
               "占输入=%-6.3f%%  结果=%s\n",
               n, allocs, peak_growth,
               100.0 * (double)peak_growth / (double)(n * sizeof(int)),
               ok ? "升序" : "错误");
        if (allocs != 0 || !ok) fails++;
        if (peak_growth > (long)(n * sizeof(int)) / 10) {
            printf("  ✗ 峰值超过输入一成\n");
            fails++;
        }
        free(ref); free(a);
    }
    printf("结束存活=%ld 字节（应为 0，无泄漏）；基线进程自身约 4KiB\n", g_live);
    printf("堆：%s\n", fails ? "不达标" : "全程 0 次分配、峰值远低于输入一成");
    return fails ? 1 : 0;
}
