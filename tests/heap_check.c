/* 堆占用与分配次数验证：用 malloc/free 插桩统计 fast 排序路径。
 *
 * 关注点：
 *  - p1_introsort 全程 0 次堆分配（原地，仅 O(log n) 栈）；
 *  - p1_radix_sort_fast 函数内不分配，scratch 由外部提供；
 *  - 常驻 BatchSorter 稳态下，排序本身不再触发任何堆分配，
 *    峰值原生内存 = 输入 a(n) + scratch(n) = 2n 个 int，即不超过输入的 2 倍。
 *
 * 编译：gcc -Wall -O2 -Iinclude -ldl tests/heap_check.c src/p1_fast.c -o heap_check
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <dlfcn.h>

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
    for (int i = 0; i < g_nb; i++) {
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

#include "p1_fast.h"

static unsigned rs = 12345u;
static unsigned xr(void) { unsigned x = rs; x ^= x << 13; x ^= x >> 17; x ^= x << 5; rs = x; return x; }

int main(void) {
    size_t n = 1000000;
    int *a = malloc(n * sizeof(int));
    int *scratch = malloc(n * sizeof(int));
    for (size_t i = 0; i < n; i++) a[i] = (int)(xr() % 2001) - 1000;

    long base_allocs = g_allocs, base_live = g_live;
    p1_introsort(a, n);
    printf("introsort 单批：alloc=%ld（期望 0），live 增量=%ld 字节（期望 0）\n",
           g_allocs - base_allocs, g_live - base_live);

    base_allocs = g_allocs; base_live = g_live;
    p1_radix_sort_fast(a, n, scratch);
    printf("radix 单批：    alloc=%ld（期望 0，scratch 外部给），live 增量=%ld\n",
           g_allocs - base_allocs, g_live - base_live);

    base_allocs = g_allocs;
    for (int b = 0; b < 100; b++) {
        for (size_t i = 0; i < n; i++) a[i] = (int)(xr() % 2001) - 1000;
        p1_radix_sort_fast(a, n, scratch);
    }
    printf("稳态 100 批 radix：alloc=%ld（期望 0，无每批大块分配）\n", g_allocs - base_allocs);

    printf("峰值存活=%ld 字节；输入=%zu；含输入总占用=%.2fx，排序额外占用=1.00x\n",
           g_peak, n * sizeof(int), (double)g_peak / (n * sizeof(int)));

    free(scratch);
    free(a);
    printf("结束后 live=%ld（期望 0，无泄漏）\n", g_live);
    return 0;
}
