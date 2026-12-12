/* -*- coding: utf-8 -*-
 * bench_is_sorted.c —— p1_is_sorted 任务书验收台。
 *
 * 任务书五样（一条不落）：
 *   1. 乱序返回 0（开头 / 中间 / 末尾各注入一处下降，外加随机序列）；
 *   2. 升序返回 1（n = 24,000,000）；
 *   3. 全部相同时返回 1；
 *   4. 只有一个数时返回 1；
 *   5. 两千四百万个 int 判一遍 best-of-? <= 9 ms（硬门禁，不过则退出码 2）。
 *
 * 直接链接 build/<mode>/perf1.o，测的是库里真实导出的 p1_is_sorted
 * （含运行时 AVX-512/AVX2/标量分派）。
 *
 * 用法：
 *   gcc -O2 -Iinclude bench/bench_is_sorted.c build/plain/perf1.o -o /tmp/bench_is_sorted
 *   /tmp/bench_is_sorted [N] [REPS]
 */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include "perf1.h"

#ifndef DEFAULT_N
#define DEFAULT_N 24000000u
#endif
#ifndef DEFAULT_REPS
#define DEFAULT_REPS 21
#endif
#define BUDGET_MS 9.0

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1e3 + (double)ts.tv_nsec * 1e-6;
}

static int cmp_double(const void *x, const void *y) {
    double a = *(const double *)x, b = *(const double *)y;
    return (a > b) - (a < b);
}

/* 对拍用朴素参考（只在小规模和断言值上用） */
static int ref_is_sorted(const int *a, size_t n) {
    for (size_t i = 1; i < n; i++) if (a[i - 1] > a[i]) return 0;
    return 1;
}

static int g_fails = 0;

static void check(const char *what, int got, int want) {
    if (got != want) {
        printf("  [FAIL] %s: got %d want %d\n", what, got, want);
        g_fails++;
    } else {
        printf("  [ok]   %s = %d\n", what, got);
    }
}

/* 跑一个场景：预热 3 次，REPS 次计时，返回 best/median（ms） */
static void measure(const char *name, const int *a, size_t n, int reps,
                    double *out_best, double *out_med) {
    volatile int sink = 0;
    for (int w = 0; w < 3; w++) sink ^= p1_is_sorted(a, n);
    double *ts = (double *)malloc((size_t)reps * sizeof(double));
    if (!ts) { perror("malloc"); exit(3); }
    int expect = ref_is_sorted(a, n);
    for (int r = 0; r < reps; r++) {
        double t0 = now_ms();
        int r_ = p1_is_sorted(a, n);
        double t1 = now_ms();
        ts[r] = t1 - t0;
        sink ^= r_;
        if (r_ != expect) {
            printf("  [FAIL] %s 第 %d 次结果 %d 与参考 %d 不一致\n", name, r, r_, expect);
            g_fails++;
        }
    }
    qsort(ts, (size_t)reps, sizeof(double), cmp_double);
    *out_best = ts[0];
    *out_med = ts[reps / 2];
    printf("  %-14s n=%-8zu best=%6.3f ms  median=%6.3f ms  worst=%6.3f ms  -> %s\n",
           name, n, ts[0], ts[reps / 2], ts[reps - 1],
           expect ? "sorted" : "unsorted");
    free(ts);
    (void)sink;
}

int main(int argc, char **argv) {
    size_t n = (argc > 1) ? (size_t)strtoull(argv[1], NULL, 10) : DEFAULT_N;
    int reps = (argc > 2) ? atoi(argv[2]) : DEFAULT_REPS;
    if (reps < 3) reps = 3;

    printf("== p1_is_sorted 验收：n=%zu reps=%d budget=%.1fms ==\n", n, reps, BUDGET_MS);
    printf("CPU: %s\n", "x86_64 (运行时分派 AVX-512/AVX2/标量)");

    /* ---- 任务书第 4 条：只有一个数 ---- */
    int one = 42;
    check("single element", p1_is_sorted(&one, 1), 1);
    check("empty", p1_is_sorted(&one, 0), 1);

    /* ---- 小规模五样语义（含相等与乱序） ---- */
    int asc8[8] = {1, 2, 3, 4, 5, 6, 7, 8};
    int eq8[8] = {3, 3, 3, 3, 3, 3, 3, 3};
    int bad_head[8] = {9, 0, 1, 2, 3, 4, 5, 6};
    int bad_tail[8] = {0, 1, 2, 3, 4, 5, 6, -1};
    check("ascending small", p1_is_sorted(asc8, 8), 1);
    check("all equal small", p1_is_sorted(eq8, 8), 1);
    check("disorder at head", p1_is_sorted(bad_head, 8), 0);
    check("disorder at tail", p1_is_sorted(bad_tail, 8), 0);

    /* ---- 24M 大缓冲场景（aligned_alloc 要求尺寸是对齐的整数倍） ---- */
    size_t bytes = (n * sizeof(int) + 63u) & ~(size_t)63u;
    int *a = (int *)aligned_alloc(64, bytes);
    if (!a) { perror("aligned_alloc"); return 3; }

    double best, med;
    int gate_ok = 1;

    for (size_t i = 0; i < n; i++) a[i] = (int)i;            /* 升序 */
    check("24M ascending", p1_is_sorted(a, n), 1);
    measure("ascending", a, n, reps, &best, &med);
    printf("  带宽(best) = %.1f GB/s（按读 %zu 字节计）\n",
           (double)n * sizeof(int) / (best * 1e-3) / 1e9, n * sizeof(int));
    if (best > BUDGET_MS) {
        printf("  [GATE FAIL] ascending best=%.3fms > %.1fms\n", best, BUDGET_MS);
        gate_ok = 0;
    } else {
        printf("  [GATE PASS] ascending best=%.3fms <= %.1fms（余量 %.1fx）\n",
               best, BUDGET_MS, BUDGET_MS / best);
    }

    for (size_t i = 0; i < n; i++) a[i] = 7;                  /* 全相同 */
    check("24M all equal", p1_is_sorted(a, n), 1);
    measure("all_equal", a, n, reps, &best, &med);
    if (best > BUDGET_MS) { printf("  [GATE WARN] all_equal best=%.3fms > %.1fms\n", best, BUDGET_MS); }

    for (size_t i = 0; i < n; i++) a[i] = (int)i;
    a[0] = (int)n + 100; a[1] = -1;                          /* 乱序在开头 */
    check("24M head disorder", p1_is_sorted(a, n), 0);
    measure("head_bad", a, n, reps, &best, &med);

    for (size_t i = 0; i < n; i++) a[i] = (int)i;
    a[n / 2] = (int)n + 1; a[n / 2 + 1] = 0;                 /* 乱序在中间 */
    check("24M mid disorder", p1_is_sorted(a, n), 0);
    measure("mid_bad", a, n, reps, &best, &med);

    for (size_t i = 0; i < n; i++) a[i] = (int)i;
    a[n - 2] = (int)n + 1; a[n - 1] = -1;                    /* 乱序在末尾 */
    check("24M tail disorder", p1_is_sorted(a, n), 0);
    measure("tail_bad", a, n, reps, &best, &med);

    /* 确定性 LCG 伪随机（第一个下降点位置随机） */
    unsigned s = 20261212u;
    for (size_t i = 0; i < n; i++) {
        s = s * 1103515245u + 12345u;
        a[i] = (int)(s >> 8) & 0xffff;
    }
    check("24M random", p1_is_sorted(a, n), ref_is_sorted(a, n));
    measure("random", a, n, reps, &best, &med);

    free(a);

    printf("\n== 结论：正确性 fails=%d；9ms 硬门禁 %s ==\n",
           g_fails, gate_ok ? "PASS" : "FAIL");
    if (g_fails != 0) return 1;
    return gate_ok ? 0 : 2;
}
