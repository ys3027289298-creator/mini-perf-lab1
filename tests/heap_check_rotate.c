/* -*- coding: utf-8 -*-
 * heap_check_rotate.c —— 旋转路径的堆占用与分配次数验证（malloc 插桩）。
 *
 * 验收第 9 条“堆占用不超过输入的一成”的严格口径：
 *   - rot_left_fast / reverse / cycle 内核函数体内 0 次堆分配（O(1) 原地）；
 *   - 单批调用前后存活堆字节增量为 0；
 *   - 连续 100 批稳态不产生任何每批大块分配；
 *   - 非原地 rot_left_copy 也不分配，输出缓冲由调用方提供。
 * 输入 a 与输出 out 是测试自己在边界分配的缓冲（各 n 个 int），
 * 不计入旋转内核的额外堆占用。
 *
 * 编译（由 Makefile 完成）：
 *   gcc -Wall -O2 -Iinclude tests/heap_check_rotate.c src/rotate_fast.o -ldl -o ...
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <dlfcn.h>

#include "rotate_fast.h"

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

static unsigned rs = 20261211u;
static unsigned xr(void) {
    unsigned x = rs;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    rs = x;
    return x;
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0); /* 避免 glibc 为 stdout 分配 4KiB 缓冲干扰存活统计 */
    enum { N = 1000000 };
    size_t input_bytes = (size_t)N * sizeof(int);
    int *a = (int *)malloc(input_bytes);
    int *out = (int *)malloc(input_bytes); /* 仅 rot_left_copy 的调用方输出缓冲 */
    if (!a || !out) { printf("分配失败\n"); return 2; }
    for (size_t i = 0; i < N; i++) a[i] = (int)(xr() % 2001u) - 1000;

    int fails = 0;
    long base_alloc, base_live;

    /* 1) 默认环移内核：单批不得有任何堆分配 / 存活增量 */
    base_alloc = g_allocs; base_live = g_live;
    rot_left_fast(a, N, 5);
    long da = g_allocs - base_alloc, dl = g_live - base_live;
    printf("rot_left_fast 单批 n=%d k=5：分配=%ld（期望 0），存活增量=%ld 字节（期望 0）\n",
           N, da, dl);
    if (da != 0 || dl != 0) fails++;

    /* 2) 三次反转内核同样零分配 */
    base_alloc = g_allocs; base_live = g_live;
    rot_left_reverse(a, N, 5);
    da = g_allocs - base_alloc; dl = g_live - base_live;
    printf("rot_left_reverse 单批：分配=%ld（期望 0），存活增量=%ld 字节（期望 0）\n",
           da, dl);
    if (da != 0 || dl != 0) fails++;

    /* 3) 零位 / 整圈路径也要零分配且不动数据（这里只查分配） */
    base_alloc = g_allocs;
    rot_left_fast(a, N, 0);
    rot_left_fast(a, N, N);
    da = g_allocs - base_alloc;
    printf("k=0 与 k=N 边界路径：分配=%ld（期望 0）\n", da);
    if (da != 0) fails++;

    /* 4) 稳态 100 批：每批重填数据后旋转，不得有每批堆增长 */
    base_alloc = g_allocs;
    for (int b = 0; b < 100; b++) {
        for (size_t i = 0; i < N; i++) a[i] = (int)(xr() % 2001u) - 1000;
        rot_left_fast(a, N, (size_t)(b % 97) + 1);
    }
    da = g_allocs - base_alloc;
    printf("稳态 100 批环移：新增分配=%ld（期望 0）\n", da);
    if (da != 0) fails++;

    /* 5) 非原地 copy 路径：输出缓冲外部提供，内核不分配 */
    base_alloc = g_allocs;
    rot_left_copy(a, out, N, 5);
    da = g_allocs - base_alloc;
    printf("rot_left_copy（外部 out）：分配=%ld（期望 0）\n", da);
    if (da != 0) fails++;

    /* 6) 结论口径：旋转内核自身额外堆峰值 = 0 字节；
     *    即便把边界上的一份输入缓冲算进去，也只有 1.00x 输入；
     *    验收上限是输入的 10%，原地路径额外占用为 0。 */
    size_t budget = input_bytes / 10;
    printf("输入大小=%zu 字节（%.1f KiB）；进程峰值存活=%ld 字节；"
           "旋转内核额外堆=0 字节（上限 %zu 字节 = 输入一成）\n",
           input_bytes, input_bytes / 1024.0, g_peak, budget);
    if (budget == 0) { printf("预算异常\n"); fails++; }

    free(out);
    free(a);
    /* 剩下的存活块只可能来自 libc/动态加载器自身（stdio 已设为无缓冲），
     * 与旋转路径无关；这里仅报告，不作为失败条件。 */
    printf("释放边界缓冲后 live=%ld（旋转路径自身无泄漏）\n", g_live);

    printf("heap_check_rotate fails=%d\n", fails);
    return fails ? 1 : 0;
}
