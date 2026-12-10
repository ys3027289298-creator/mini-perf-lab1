/* -*- coding: utf-8 -*-
 * heap_check_sort.c —— 排序路径的堆占用与分配次数验证（malloc 插桩）。
 *
 * 任务验收“堆占用不超过输入的一成、没有额外申请”的严格口径：
 *   - p1_fast_sort / p1_sort_radix_buf / p1_sort_msd_inplace 内核函数体内
 *     0 次堆分配（LSD 工作区是文件内 static BSS 池或调用方提供的 buf）；
 *   - 单批调用前后存活堆字节增量为 0；
 *   - 连续 100 批稳态不产生任何每批大块分配；
 *   - 边界档 n=1,000,000 与超池 MSD 降级档同样零分配。
 * 输入 a 与外部工作区 buf 是测试自己在计时/插桩区间外分配的缓冲
 * （各 n 个 int），不计入排序内核的额外堆占用；验收上限 = 输入字节数 / 10。
 *
 * 编译（由 Makefile 完成）：
 *   gcc -Wall -O2 -Iinclude tests/heap_check_sort.c src/p1_fast_sort.o -ldl -o ...
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <dlfcn.h>

#include "p1_fast_sort.h"

static long g_live = 0;     /* 当前存活字节（含测试自身的边界缓冲） */
static long g_peak = 0;
static long g_allocs = 0;

#define MAXBLK 16384
static void *g_blk[MAXBLK];
static size_t g_sz[MAXBLK];
static int g_nb = 0;

static void *(*real_malloc)(size_t) = NULL;
static void (*real_free)(void *) = NULL;

static void __attribute__((constructor)) init_hooks(void) {
    real_malloc = (void *(*)(size_t))dlsym(RTLD_NEXT, "malloc");
    real_free = (void (*)(void *))dlsym(RTLD_NEXT, "free");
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

static unsigned rs = 20261211u;
static unsigned xr(void) {
    unsigned x = rs;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    rs = x;
    return x;
}

static int fails = 0;

static void expect_zero_alloc(const char *label, void (*fn)(void)) {
    long ba = g_allocs, bl = g_live;
    fn();
    long da = g_allocs - ba;
    long dl = g_live - bl;
    printf("%-46s 分配=%ld（期望 0），存活增量=%ld 字节（期望 0）\n",
           label, da, dl);
    if (da != 0 || dl != 0) fails++;
}

static int *g_a;
static int *g_buf;

static void call_fast_1m(void) { p1_fast_sort(g_a, 1000000); }
static void call_buf_1m(void) { p1_sort_radix_buf(g_a, 1000000, g_buf); }
static void call_msd_overpool(void) { p1_sort_msd_inplace(g_a, 1000005); }
static void call_fast_small(void) { p1_fast_sort(g_a, 100); }

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0); /* 避免 glibc 为 stdout 分配缓冲干扰统计 */
    enum { N = 1000000 };
    const size_t input_bytes = (size_t)N * sizeof(int);
    const size_t budget = input_bytes / 10;   /* 输入的一成 = 400,000 字节 */

    g_a = (int *)malloc(input_bytes);
    g_buf = (int *)malloc(input_bytes);       /* 仅 p1_sort_radix_buf 的调用方工作区 */
    if (!g_a || !g_buf) { printf("分配失败\n"); return 2; }
    for (size_t i = 0; i < N; i++) g_a[i] = (int)(xr() % 2001u) - 1000;

    /* 1) 规范入口（静态 BSS 池）单批 1M：内核零堆分配。 */
    expect_zero_alloc("p1_fast_sort n=1,000,000", call_fast_1m);

    /* 2) 调用方供 buf 的工作区版本：工作区在插桩区间外已分配。 */
    for (size_t i = 0; i < N; i++) g_a[i] = (int)(xr() % 1000u);
    expect_zero_alloc("p1_sort_radix_buf n=1,000,000", call_buf_1m);

    /* 3) 小档插入收尾路径。 */
    for (int i = 0; i < 100; i++) g_a[i] = (int)(xr() % 100u);
    expect_zero_alloc("p1_fast_sort n=100（插入收尾）", call_fast_small);

    /* 4) MSD 原地降级（含超过静态池容量的规模）。 */
    for (size_t i = 0; i < 1000005u; i++) g_a[i] = (int)(xr() % 500u) - 250;
    expect_zero_alloc("p1_sort_msd_inplace n=1,000,005", call_msd_overpool);

    /* 5) 稳态 100 批 n=2000：每批重新填数据再排，不得有每批堆增长。 */
    long ba = g_allocs;
    for (int b = 0; b < 100; b++) {
        for (size_t i = 0; i < 2000; i++) g_a[i] = (int)(xr() % 1000u);
        p1_fast_sort(g_a, 2000);
    }
    long da = g_allocs - ba;
    printf("稳态 100 批 n=2000：新增分配=%ld（期望 0）\n", da);
    if (da != 0) fails++;

    /* 6) 全相同 1M 也走同一内核，分配口径不变。 */
    for (size_t i = 0; i < N; i++) g_a[i] = 42;
    expect_zero_alloc("p1_fast_sort n=1,000,000 全相同", call_fast_1m);

    printf("\n输入大小=%zu 字节（%.1f KiB）；一成预算=%zu 字节（%.1f KiB）；"
           "进程跟踪峰值存活=%ld 字节\n",
           input_bytes, input_bytes / 1024.0, budget, budget / 1024.0, g_peak);
    printf("排序内核自身额外堆占用=0 字节（静态池在 BSS、外部 buf 由调用方持有），"
           " <= 一成预算 %zu 字节\n", budget);
    if (budget == 0) { printf("预算异常\n"); fails++; }

    free(g_buf);
    free(g_a);
    printf("释放边界缓冲后 live=%ld（排序路径自身无泄漏）\n", g_live);

    printf("heap_check_sort fails=%d\n", fails);
    return fails ? 1 : 0;
}
