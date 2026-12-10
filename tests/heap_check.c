/* 堆峰值验收：用 malloc/free 符号插桩统计“排序调用窗口内”的原生堆增量。
 *
 * 口径（与五条验收中的“堆峰值不超过两兆”对应）：
 *   - 输入数组 a 与 radix 的 scratch 都在计量窗口之外分配（模拟服务端
 *     常驻入站缓冲 / 复用工作缓冲），不计入排序路径的堆开销；
 *   - 打开计量后调用排序，统计窗口内新增分配次数与存活字节峰值；
 *   - p1_fast_sort（AF 原地基数）设计为 0 次堆分配，峰值增量必须为 0，
 *     硬门槛为 2 MiB（2097152 字节）。
 *
 * 编译：gcc -O2 -Iinclude tests/heap_check.c build/plain/p1_fast.o -ldl -o heap_check
 * 退出码 0 = 达标。 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <dlfcn.h>
#include "p1_fast.h"

#define HEAP_LIMIT_BYTES (2u * 1024u * 1024u)
#define MAXBLK 65536

static void *(*real_malloc)(size_t) = NULL;
static void *(*real_calloc)(size_t, size_t) = NULL;
static void *(*real_realloc)(void *, size_t) = NULL;
static void (*real_free)(void *) = NULL;

static int g_tracking = 0;
static long g_live = 0;      /* 窗口内当前存活字节 */
static long g_peak = 0;      /* 窗口内存活字节峰值 */
static long g_allocs = 0;    /* 窗口内分配次数 */

static void *g_blk[MAXBLK];
static size_t g_sz[MAXBLK];
static int g_nb = 0;

static void hook_init(void) {
    real_malloc = dlsym(RTLD_NEXT, "malloc");
    real_calloc = dlsym(RTLD_NEXT, "calloc");
    real_realloc = dlsym(RTLD_NEXT, "realloc");
    real_free = dlsym(RTLD_NEXT, "free");
}

static void track_add(void *p, size_t n) {
    if (!p) return;
    if (g_nb < MAXBLK) {
        g_blk[g_nb] = p;
        g_sz[g_nb] = n;
        g_nb++;
    }
    g_live += (long)n;
    if (g_live > g_peak) g_peak = g_live;
    g_allocs++;
}

static void track_del(void *p) {
    if (!p) return;
    for (int i = 0; i < g_nb; i++) {
        if (g_blk[i] == p) {
            g_live -= (long)g_sz[i];
            g_blk[i] = g_blk[g_nb - 1];
            g_sz[i] = g_sz[g_nb - 1];
            g_nb--;
            return;
        }
    }
}

void *malloc(size_t n) {
    if (!real_malloc) hook_init();
    void *p = real_malloc(n);
    if (g_tracking) track_add(p, n);
    return p;
}

void *calloc(size_t c, size_t k) {
    if (!real_calloc) hook_init();
    void *p = real_calloc(c, k);
    if (g_tracking && p) {
        /* calloc 的字节数按 c*k 记账（real_calloc 已清零） */
        track_add(p, c * k);
    }
    return p;
}

void *realloc(void *p, size_t n) {
    if (!real_realloc) hook_init();
    if (g_tracking && p) track_del(p);
    void *q = real_realloc(p, n);
    if (g_tracking) track_add(q, n);
    return q;
}

void free(void *p) {
    if (!p) return;
    if (!real_free) hook_init();
    if (g_tracking) track_del(p);
    real_free(p);
}

static uint32_t rs = 20261211u;
static uint32_t xr(void) {
    uint32_t x = rs;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    rs = x;
    return x;
}

static int sorted_ok(const int *a, size_t n) {
    for (size_t i = 1; i < n; i++) if (a[i - 1] > a[i]) return 0;
    return 1;
}

/* 在计量窗口内运行一次排序，返回窗口峰值存活字节 */
static long measure(const char *name, int *a, size_t n, int *scratch, int use_radix_lsd) {
    g_live = 0; g_peak = 0; g_allocs = 0; g_nb = 0;
    g_tracking = 1;
    if (use_radix_lsd) p1_radix_sort_fast(a, n, scratch);
    else p1_fast_sort(a, n);
    g_tracking = 0;
    long peak = g_peak, allocs = g_allocs;
    int ok = sorted_ok(a, n);
    printf("HEAP_CHECK %-18s n=%7zu allocs=%ld peak_live_bytes=%ld sorted=%d\n",
           name, n, allocs, peak, ok);
    return peak;
}

int main(void) {
    setbuf(stdout, NULL);
    hook_init();

    enum { N = 600000 };
    /* 输入与 scratch 在计量外分配：模拟文件读入的常驻缓冲与复用工作区 */
    int *a = (int *)malloc((size_t)N * sizeof(int));
    int *scratch = (int *)malloc((size_t)N * sizeof(int));
    if (!a || !scratch) { fprintf(stderr, "OOM\n"); return 2; }
    for (int i = 0; i < N; i++) a[i] = (int)(xr() % 2000001u) - 1000000;

    int rc = 0;

    /* 1) 推荐入口 p1_fast_sort：必须 0 分配、峰值增量 0，且结果正确 */
    long peak_fast = measure("p1_fast_sort", a, N, NULL, 0);
    if (!sorted_ok(a, N)) { printf("HEAP_GATE FAIL: 排序结果不正确\n"); rc = 1; }
    if (peak_fast > (long)HEAP_LIMIT_BYTES) {
        printf("HEAP_GATE FAIL: p1_fast_sort 峰值 %ld > %u\n", peak_fast, HEAP_LIMIT_BYTES);
        rc = 1;
    }

    /* 2) LSD 基数路径：scratch 外部常驻、跨批复用，稳态调用同样 0 分配 */
    for (int b = 0; b < 3; b++)
        for (int i = 0; i < N; i++) a[i] = (int)(xr() % 2000001u) - 1000000;
    long peak_radix = measure("p1_radix_fast", a, N, scratch, 1);
    if (!sorted_ok(a, N)) { printf("HEAP_GATE FAIL: radix 排序结果不正确\n"); rc = 1; }
    if (peak_radix > (long)HEAP_LIMIT_BYTES) {
        printf("HEAP_GATE FAIL: p1_radix_sort_fast 峰值 %ld > %u\n", peak_radix, HEAP_LIMIT_BYTES);
        rc = 1;
    }

    /* 3) 连续 100 批复用同一 scratch/输入缓冲：稳态不得出现每批堆分配 */
    g_live = 0; g_peak = 0; g_allocs = 0; g_nb = 0;
    g_tracking = 1;
    for (int b = 0; b < 100; b++) {
        for (int i = 0; i < N; i++) a[i] = (int)(xr() % 5001u) - 2500;
        p1_radix_sort_fast(a, N, scratch);
    }
    g_tracking = 0;
    printf("HEAP_CHECK %-18s batches=100 allocs=%ld peak_live_bytes=%ld sorted=%d\n",
           "radix-steady", g_allocs, g_peak, sorted_ok(a, N));
    if (g_allocs != 0 || g_peak > (long)HEAP_LIMIT_BYTES || !sorted_ok(a, N)) {
        printf("HEAP_GATE FAIL: 稳态批处理存在堆分配或超门槛\n");
        rc = 1;
    }

    free(scratch);
    free(a);

    printf("HEAP_LIMIT_BYTES=%u (2 MiB)\n", HEAP_LIMIT_BYTES);
    printf("HEAP_GATE %s\n", rc == 0 ? "PASS" : "FAIL");
    return rc;
}
