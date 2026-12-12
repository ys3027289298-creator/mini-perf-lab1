/*
 * sort_fast_bench.c —— 排序题五条验收的 C 侧全规模证据
 *
 * 运行：make bench-sort-c   （或 ./build/plain/bench_sort_fast）
 *
 * 规模严格取题面两档 27_000_000 / 54_000_000；分布对应题面采样：
 *   wide   全 int32 范围伪随机、几乎全不相同（最慢档）
 *   mostly 92% 同一个值、其余窄范围（大半相同，最快档之一）
 *   equal  全部相同（题面第 4 条：应当近乎不花时间）
 * 另带 sorted / reverse / narrow 做形态覆盖。
 *
 * 每条计时都是“一次调用”的真实墙钟；每个头条分布跑 3 次单调用，
 * 验收按最坏一次读数对照 8 秒，不用 best-of-N 粉饰。
 * 正确性用 glibc qsort 排一份参考拷贝后 memcmp：升序、值逐个相等、
 * 重复值一个不少由这一次逐字节比对同时保证。
 */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdarg.h>
#include <time.h>
#include <unistd.h>
#include "perf1.h"
#include "sort_fast.h"

#define N27 27000000u
#define N54 54000000u
#define BUDGET_SEC 8.0
#define EQUAL_BUDGET_SEC 1.0

static uint64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static unsigned g_rs = 0x243f6a88u;
static unsigned xr(void) {
    unsigned x = g_rs;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    g_rs = x;
    return g_rs;
}

static int u2i(uint32_t u) { int v; memcpy(&v, &u, 4); return v; }

static int cmp_int(const void *x, const void *y) {
    int a = *(const int *)x, b = *(const int *)y;
    return (a > b) - (a < b);
}

static int is_ascending(const int *a, size_t n) {
    for (size_t i = 1; i < n; i++) if (a[i - 1] > a[i]) return 0;
    return 1;
}

/* 分布生成；返回分布的“重复性”描述，仅用于报告。 */
static void fill_dist(int *a, size_t n, int dist) {
    g_rs = 0x243f6a88u + (unsigned)dist * 0x9e3779b9u;
    switch (dist) {
    case 0: /* wide：全 32 位域随机，几乎全不同 */
        for (size_t i = 0; i < n; i++) a[i] = u2i(xr());
        break;
    case 1: /* mostly：九成二为 7，其余窄范围 */
        for (size_t i = 0; i < n; i++)
            a[i] = (xr() % 100 < 92) ? 7 : (int)(xr() % 2001u) - 1000;
        break;
    case 2: /* equal */
        for (size_t i = 0; i < n; i++) a[i] = 42;
        break;
    case 3: /* sorted */
        for (size_t i = 0; i < n; i++) a[i] = (int)i;
        break;
    case 4: /* reverse */
        for (size_t i = 0; i < n; i++) a[i] = (int)(n - i);
        break;
    default: /* narrow：7 个值 */
        for (size_t i = 0; i < n; i++) a[i] = (int)(xr() % 7u) - 3;
        break;
    }
}

static const char *DIST_NAME[] = {"wide-distinct", "mostly-same", "all-equal",
                                  "sorted", "reverse", "narrow-7"};
/* 哪些分布在全规模做 qsort 逐字节参考（头条三档 + 形态档在 27M 全做）。 */

static int g_fail = 0;

static void check(int cond, const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    printf("    [%s] ", cond ? "PASS" : "FAIL");
    vprintf(fmt, ap);
    printf("\n");
    va_end(ap);
    if (!cond) g_fail++;
}

/* 跑一个规模档；返回该档所有单调用里的最坏耗时（秒）。 */
static double run_scale(size_t n, int do_qsort_all) {
    double worst = 0.0;
    printf("\n================ n = %zu（%.0f M） ================\n", n, n / 1e6);
    for (int d = 0; d < 6; d++) {
        int *base = malloc(n * sizeof(int));
        int *ref = malloc(n * sizeof(int));
        int *work = malloc(n * sizeof(int));
        if (!base || !ref || !work) { printf("OOM at dist %d\n", d); exit(2); }
        fill_dist(base, n, d);
        memcpy(ref, base, n * sizeof(int));

        /* 参考排序：27M 六档全做；54M 只对头条三档做（其余由小对拍覆盖）。 */
        int use_ref = do_qsort_all || d <= 2;
        if (use_ref) qsort(ref, n, sizeof(int), cmp_int);

        double times[3] = {0, 0, 0};
        int sorted_ok = 1, multiset_ok = 1;
        for (int trial = 0; trial < 3; trial++) {
            memcpy(work, base, n * sizeof(int));
            uint64_t t0 = now_ns();
            p1_fast_sort(work, n);
            uint64_t dt = now_ns() - t0;
            times[trial] = dt / 1e9;
            if (times[trial] > worst) worst = times[trial];
            if (!is_ascending(work, n)) sorted_ok = 0;
            if (use_ref && memcmp(work, ref, n * sizeof(int)) != 0) multiset_ok = 0;
        }

        double mn = times[0], mx = times[0], sum = 0;
        for (int t = 0; t < 3; t++) { if (times[t] < mn) mn = times[t]; if (times[t] > mx) mx = times[t]; sum += times[t]; }
        printf("  %-14s single=%.3f/%.3f/%.3f s (min %.3f avg %.3f max %.3f)%s\n",
               DIST_NAME[d], times[0], times[1], times[2], mn, sum / 3, mx,
               use_ref ? "  qsort-ref checked" : "  structural-only");

        if (d <= 2 || do_qsort_all)
            check(sorted_ok, "输出升序");
        else
            check(sorted_ok, "输出升序（形态档）");
        if (use_ref)
            check(multiset_ok, "与 qsort 参考逐字节相等（值逐个相等、重复不丢）");

        if (d == 2) {
            check(mx <= EQUAL_BUDGET_SEC, "全等输入单次耗时 <= %.2f s（实测最大 %.3f s）"
                  , EQUAL_BUDGET_SEC, mx);
        }
        free(base); free(ref); free(work);
    }
    check(worst <= BUDGET_SEC, "本档所有单调用最坏 %.3f s <= 8.000 s", worst);
    return worst;
}

int main(void) {
    setbuf(stdout, NULL);
    long ncpu = sysconf(_SC_NPROCESSORS_ONLN);
    printf("sort_fast acceptance: kernel=p1_fast_sort cutoff=%d cpus=%ld\n",
           p1_fast_cutoff(), ncpu);

    double w27 = run_scale(N27, 1);
    double w54 = run_scale(N54, 0);

    /* 再证明仓库原入口 p1_radix_sort 已接到同一快内核（27M wide 单次）。 */
    {
        size_t n = N27;
        int *a = malloc(n * sizeof(int));
        if (!a) { printf("OOM\n"); return 2; }
        fill_dist(a, n, 0);
        uint64_t t0 = now_ns();
        p1_radix_sort(a, n);
        double dt = (now_ns() - t0) / 1e9;
        int ok = is_ascending(a, n);
        printf("\n  原入口 p1_radix_sort(27M wide) 单次 %.3f s ascending=%d\n", dt, ok);
        check(ok && dt <= BUDGET_SEC, "既有 p1_radix_sort 符号走快路径且 <= 8 s");
        free(a);
        if (dt > w27) w27 = dt;
    }

    printf("\n================ 五条验收汇总 ================\n");
    printf("  1 升序：各档各次均检查\n");
    printf("  2 值与输入逐个相等：qsort 参考 memcmp（27M 六档 + 54M 头条三档）\n");
    printf("  3 重复值一个不少：memcmp 参考（含 mostly/all-equal/narrow）\n");
    printf("  4 全部相同不花时间：见 all-equal 行与专项判定（阈值 %.0f s）\n", EQUAL_BUDGET_SEC);
    printf("  5 时限：27M 最坏单调用 %.3f s；54M 最坏单调用 %.3f s（预算各 8.000 s）\n", w27, w54);
    int time_ok = w27 <= BUDGET_SEC && w54 <= BUDGET_SEC;
    check(time_ok, "两档规模单次调用都不超过 8 秒");

    printf("\nSORT_FAST_BENCH RESULT: %s（fails=%d）\n", g_fail ? "FAIL" : "PASS", g_fail);
    return g_fail ? 1 : 0;
}
