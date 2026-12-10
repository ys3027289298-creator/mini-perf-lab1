/*
 * heap_check.c —— 证明 fsort 排序路径自身零堆分配。
 *
 * 用 dlsym(RTLD_NEXT) 接管 malloc/calloc/realloc/free，统计
 * fs_sort_i32 调用窗口内的分配次数与存活字节增量。输入数组在
 * 计量窗口外分配；四个规模各跑一批 + 100 批稳态重复。
 *
 * 编译（见 Makefile）：
 *   gcc -O2 -Iinclude tests/heap_check.c src/fsort.c -ldl -o build/plain/heap_check
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <dlfcn.h>
#include "fsort.h"

static long g_live = 0;
static long g_peak = 0;
static long g_allocs = 0;

#define MAXBLK 16384
static void *g_blk[MAXBLK];
static size_t g_sz[MAXBLK];
static int g_nb = 0;

static void *(*real_malloc)(size_t) = NULL;
static void *(*real_calloc)(size_t, size_t) = NULL;
static void *(*real_realloc)(void *, size_t) = NULL;
static void (*real_free)(void *) = NULL;

static void init_hooks(void) {
    real_malloc = (void *(*)(size_t))dlsym(RTLD_NEXT, "malloc");
    real_calloc = (void *(*)(size_t, size_t))dlsym(RTLD_NEXT, "calloc");
    real_realloc = (void *(*)(void *, size_t))dlsym(RTLD_NEXT, "realloc");
    real_free = (void (*)(void *))dlsym(RTLD_NEXT, "free");
}

void *malloc(size_t n) {
    if (!real_malloc) init_hooks();
    void *p = real_malloc(n);
    if (p) {
        g_live += (long)n;
        if (g_live > g_peak) g_peak = g_live;
        g_allocs++;
        if (g_nb < MAXBLK) { g_blk[g_nb] = p; g_sz[g_nb] = n; g_nb++; }
    }
    return p;
}

void *calloc(size_t c, size_t k) {
    size_t n = c * k;
    if (!real_calloc) init_hooks();
    void *p = real_calloc(c, k);
    if (p) {
        g_live += (long)n;
        if (g_live > g_peak) g_peak = g_live;
        g_allocs++;
        if (g_nb < MAXBLK) { g_blk[g_nb] = p; g_sz[g_nb] = n; g_nb++; }
    }
    return p;
}

void *realloc(void *p, size_t n) {
    if (!real_realloc) init_hooks();
    if (!p) return malloc(n);
    for (int i = 0; i < g_nb; i++) {
        if (g_blk[i] == p) {
            g_live += (long)n - (long)g_sz[i];
            g_sz[i] = n;
            return real_realloc(p, n);
        }
    }
    void *q = real_realloc(p, n);
    if (q) { g_live += (long)n; g_allocs++; }
    return q;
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

static unsigned rs = 777u;
static unsigned xr(void) { unsigned x = rs; x ^= x << 13; x ^= x >> 17; x ^= x << 5; rs = x; return x; }

int main(void) {
    setbuf(stdout, NULL);
    int bad = 0;
    size_t sizes[] = {2000, 20000, 200000, 1000000};
    for (size_t si = 0; si < 4; si++) {
        size_t n = sizes[si];
        int *a = malloc(n * sizeof(int));
        for (size_t i = 0; i < n; i++) a[i] = (int)(xr() % 2000) - 1000;

        long a0 = g_allocs, live0 = g_live;
        fs_cmp_reset();
        fs_sort_i32(a, n);
        long da = g_allocs - a0, dl = g_live - live0;
        /* 正确性顺带核对（有序） */
        int sorted = 1;
        for (size_t i = 1; i < n; i++) if (a[i - 1] > a[i]) { sorted = 0; break; }
        double ratio = (double)(dl > 0 ? dl : 0) / (double)(n * sizeof(int));
        printf("n=%8zu: sort 窗口 malloc 次数=%ld（期望0），存活增量=%ld B，"
               "辅助堆/输入=%.4f（上限0.10），sorted=%d\n",
               n, da, dl, ratio, sorted);
        if (da != 0 || dl != 0 || ratio > 0.10 || !sorted) bad = 1;

        /* 稳态 100 批：每批重填再排，计数窗口 */
        long a1 = g_allocs;
        for (int b = 0; b < 100; b++) {
            for (size_t i = 0; i < n; i++) a[i] = (int)(xr() % 2000) - 1000;
            fs_sort_i32(a, n);
        }
        long da100 = g_allocs - a1;
        printf("           稳态 100 批 malloc 次数增量=%ld（期望0）\n", da100);
        if (da100 != 0) bad = 1;
        free(a);
    }
    printf("heap_check %s\n", bad ? "FAIL" : "PASS");
    return bad ? 1 : 0;
}
