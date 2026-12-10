/*
 * 新快路径的堆行为验证（malloc/free 插桩，同系列 lab 的 heap_check 做法）。
 *
 * 关注点：
 *  - 索引构建一次性分配：表副本 n*4（64B 对齐）+ 一级目录 n/32*4 +
 *    二级目录 n/(32*64)*4 + 索引结构体；
 *  - 构建完成后，无论跑多少批 lb_index_batch_i32 / lb_index_lower_bound /
 *    lb_lower_bound_batch_i32，都不应再发生任何堆分配（批量内核只用栈上
 *    LB_CHUNK=64 的暂存数组）；
 *  - 释放索引与输入后存活字节归零（无泄漏）。
 *
 * 编译（Makefile 已接）：
 *   gcc -O2 -Iinclude tests/heap_check_lb.c build/plain/lb_fast.o -ldl -o heap_check_lb
 */
#define _GNU_SOURCE
#include "lb_fast.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <dlfcn.h>

static long g_live = 0;
static long g_peak = 0;
static long g_allocs = 0;

#define MAXBLK 16384
static void *g_blk[MAXBLK];
static size_t g_sz[MAXBLK];
static int g_nb = 0;

static void *(*real_malloc)(size_t) = NULL;
static void *(*real_calloc)(size_t, size_t) = NULL;
static void *(*real_aligned_alloc)(size_t, size_t) = NULL;
static void (*real_free)(void *) = NULL;
static int g_initing = 0;

static void init_hooks(void) {
    if (real_malloc || g_initing) return;
    g_initing = 1;
    real_malloc = (void *(*)(size_t))dlsym(RTLD_NEXT, "malloc");
    real_calloc = (void *(*)(size_t, size_t))dlsym(RTLD_NEXT, "calloc");
    real_aligned_alloc =
        (void *(*)(size_t, size_t))dlsym(RTLD_NEXT, "aligned_alloc");
    real_free = (void (*)(void *))dlsym(RTLD_NEXT, "free");
    g_initing = 0;
}

static void track_add(void *p, size_t n) {
    if (!p) return;
    g_live += (long)n;
    if (g_live > g_peak) g_peak = g_live;
    g_allocs++;
    if (g_nb < MAXBLK) { g_blk[g_nb] = p; g_sz[g_nb] = n; g_nb++; }
}

void *malloc(size_t n) {
    if (!real_malloc) init_hooks();
    void *p = real_malloc ? real_malloc(n) : NULL;
    track_add(p, n);
    return p;
}

void *calloc(size_t c, size_t k) {
    size_t n = c * k;
    if (!real_calloc) init_hooks();
    void *p = real_calloc ? real_calloc(c, k) : NULL;
    if (p) { memset(p, 0, n); track_add(p, n); }
    return p;
}

void *aligned_alloc(size_t alignment, size_t size) {
    if (!real_aligned_alloc) init_hooks();
    void *p = real_aligned_alloc ? real_aligned_alloc(alignment, size) : NULL;
    track_add(p, size);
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
    if (real_free) real_free(p);
}

static uint32_t rs = 12345u;
static uint32_t xr(void) {
    uint32_t x = rs; x ^= x << 13; x ^= x >> 17; x ^= x << 5; rs = x; return x;
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    init_hooks();

    const size_t n = 1000000;
    int *a = (int *)malloc(n * sizeof(int));
    for (size_t i = 0; i < n; i++) a[i] = (int)((uint64_t)i * 1000003u / n);

    /* 预热 stdio 等可能的延迟分配，使后续计数只反映索引/查询路径 */
    printf("heap_check_lb 启动 n=%zu\n", n);

    long allocs_before_build = g_allocs;
    long live_before_build = g_live;
    lb_index_t *ix = lb_index_build_i32(a, n);
    if (!ix) { printf("索引构建失败\n"); return 1; }
    long build_allocs = g_allocs - allocs_before_build;
    long build_live = g_live - live_before_build;
    printf("索引构建：分配次数=%ld，新增存活=%ld 字节（表副本 %zu + 目录 %zu）\n",
           build_allocs, build_live,
           lb_index_table_bytes(ix), lb_index_dir_bytes(ix));

    enum { M = 10000, BATCHES = 200 };
    int *keys = (int *)malloc(M * sizeof(int));
    uint64_t *out = (uint64_t *)malloc(M * sizeof(uint64_t));
    for (unsigned i = 0; i < M; i++) keys[i] = (int)(xr() % 2000005u) - 2;

    long a0 = g_allocs, l0 = g_live;
    volatile uint64_t sink = 0;
    for (int b = 0; b < BATCHES; b++) {
        lb_index_batch_i32(ix, keys, M, out);
        for (unsigned i = 0; i < M; i += 131) sink += out[i];
    }
    for (int i = 0; i < 100000; i++)
        sink += (uint64_t)lb_index_lower_bound(ix, keys[i % M]);
    for (int b = 0; b < 50; b++)
        lb_lower_bound_batch_i32(a, n, keys, M, out);
    long steady_allocs = g_allocs - a0;
    long steady_live_delta = g_live - l0;
    printf("稳态 %d 批×%d 键 + 10 万单查 + 50 批直接二分：\n", BATCHES, M);
    printf("  新增分配次数=%ld（期望 0），存活字节变化=%ld（期望 0），sink=%llu\n",
           steady_allocs, steady_live_delta, (unsigned long long)sink);

    printf("峰值存活=%ld 字节；输入表=%zu 字节；索引总占用/输入=%.3fx"
           "（表副本 1.000 + 目录 %.4f）\n",
           g_peak, n * sizeof(int),
           (double)(lb_index_table_bytes(ix) + lb_index_dir_bytes(ix)) /
               (double)(n * sizeof(int)),
           (double)lb_index_dir_bytes(ix) / (double)(n * sizeof(int)));

    lb_index_free(ix);
    free(keys);
    free(out);
    free(a);
    /* 我们的跟踪块 g_blk 是静态数组，不计入堆；这里看被跟踪的存活 */
    printf("全部释放后 tracked live=%ld（期望 0，无泄漏）\n", g_live);

    int fail = 0;
    if (steady_allocs != 0 || steady_live_delta != 0) {
        printf("FAIL: 稳态路径出现堆分配\n"); fail = 1;
    }
    if (g_live != 0) {
        printf("FAIL: 存在堆泄漏\n"); fail = 1;
    }
    printf("heap_check_lb: %s\n", fail ? "FAIL" : "PASS");
    return fail;
}
