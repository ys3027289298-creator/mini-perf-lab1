/*
 * 缺数查找：C 原生正确性 + 单调用计时基准。
 *
 * 运行：./build/plain/missing_bench
 *
 * 两档规模 n = 16_000_000 / 32_000_000，区间固定 [1, n+1]
 * （宽度 n+1，恰缺一个），分别构造缺最小值（偏移 0）、
 * 缺中间（偏移 n/2）、缺最大值（偏移 n）三组输入。
 *
 * 计时方法（避免“多轮取最小”冒充单次耗时）：
 *   每次测量只包一次内核调用，warmup 后连续取 31 个单调用样本，
 *   打印 min / 中位数 / p95 / max，单位毫秒。
 *   12 ms 门槛同时对照中位数与最差单样本。
 *
 * 正确性失败返回非零；计时超门槛只打印 GATE 状态（环境噪声记录在案，
 * 五条验收的强制断言在 bench/bench_missing.py）。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <time.h>

#include "perf1.h"
#include "missing_fast.h"

#define N1 16000000u
#define N2 32000000u
#define BUDGET_MS 12.0
#define WARMUP 5
#define SAMPLES 31

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1000.0 + (double)ts.tv_nsec / 1.0e6;
}

static int cmp_double(const void *x, const void *y) {
    double a = *(const double *)x, b = *(const double *)y;
    return (a > b) - (a < b);
}

/* 构造“区间 [1, n+1] 缺掉偏移 k（缺失值 = 1+k）”的输入。 */
static void build_case(int *a, size_t n, size_t k) {
    for (size_t i = 0; i < n; i++) {
        long long v = 1 + (long long)i + (i >= k ? 1 : 0);
        a[i] = (int)v;
    }
}

static int check_case(const int *a, size_t n, int lo, int hi, int expect,
                      int *mismatches) {
    int bad = 0;

    int mok = 0;
    int got_marker = p1_find_missing_marker((const int32_t *)a, n,
                                            (int32_t)lo, (int32_t)hi, &mok);
    if (!mok || got_marker != expect) {
        printf("    marker: got %d (ok=%d) expect %d\n", got_marker, mok, expect);
        bad++;
    }

    long got_wrap = p1_find_missing(a, n, lo, hi);
    if (got_wrap != (long)expect) {
        printf("    p1_find_missing wrapper: got %ld expect %d\n", got_wrap, expect);
        bad++;
    }

    const char *names[] = {"scalar", "avx2", "avx512"};
    for (size_t j = 0; j < sizeof(names) / sizeof(names[0]); j++) {
        const char *actual = p1_missing_force_kernel(names[j]);
        if (strcmp(actual, names[j]) != 0) continue; /* 本机不支持该宽度 */
        int got = p1_find_missing_fast((const int32_t *)a, n,
                                       (int32_t)lo, (int32_t)hi);
        if (got != expect) {
            printf("    kernel %s: got %d expect %d\n", names[j], got, expect);
            bad++;
        }
    }
    p1_missing_force_kernel(NULL); /* 恢复自动分派 */

    if (bad) *mismatches += bad;
    return bad;
}

static void time_kernel(const char *label, const int *a, size_t n,
                        int lo, int hi, int use_wrapper) {
    double s[SAMPLES];
    volatile int sink = 0;

    for (int w = 0; w < WARMUP; w++) {
        if (use_wrapper) sink += (int)p1_find_missing(a, n, lo, hi);
        else sink += p1_find_missing_fast((const int32_t *)a, n,
                                          (int32_t)lo, (int32_t)hi);
    }
    for (int i = 0; i < SAMPLES; i++) {
        double t0 = now_ms();
        int r;
        if (use_wrapper) r = (int)p1_find_missing(a, n, lo, hi);
        else r = p1_find_missing_fast((const int32_t *)a, n,
                                      (int32_t)lo, (int32_t)hi);
        double t1 = now_ms();
        s[i] = t1 - t0;
        sink += r;
    }
    (void)sink;

    double sorted[SAMPLES];
    memcpy(sorted, s, sizeof s);
    qsort(sorted, SAMPLES, sizeof(double), cmp_double);
    double sum = 0;
    for (int i = 0; i < SAMPLES; i++) sum += s[i];
    double mn = sorted[0];
    double med = sorted[SAMPLES / 2];
    double p95 = sorted[(int)(0.95 * (SAMPLES - 1))];
    double mx = sorted[SAMPLES - 1];
    double mean = sum / SAMPLES;
    int gate = (med <= BUDGET_MS && mx <= BUDGET_MS);
    printf("  %-14s min=%6.3f med=%6.3f p95=%6.3f max=%6.3f mean=%6.3f ms  "
           "med/max<=%4.0fms %s\n",
           label, mn, med, p95, mx, mean, BUDGET_MS, gate ? "GATE-OK" : "GATE-FAIL");
}

static int run_scale(unsigned n) {
    int *a = NULL;
    size_t bytes = (size_t)n * sizeof(int);
    bytes = (bytes + 63u) & ~(size_t)63u;
    if (posix_memalign((void **)&a, 64, bytes) != 0) {
        printf("n=%u: 分配失败\n", n);
        return 1;
    }

    int lo = 1, hi = (int)((unsigned long long)n + 1);
    size_t ks[3] = {0, (size_t)n / 2, (size_t)n};
    const char *kn[3] = {"缺最小值(偏移0)", "缺中间(偏移n/2)", "缺最大值(偏移n)"};
    int mismatches = 0;

    printf("\n=== n=%u  区间 [%d,%d] 宽 %u，内核=%s ===\n",
           n, lo, hi, n + 1u, p1_missing_kernel_name());

    for (int c = 0; c < 3; c++) {
        build_case(a, n, ks[c]);
        int expect = lo + (int)ks[c];
        int bad = check_case(a, n, lo, hi, expect, &mismatches);
        printf("  正确性 %-16s 期望=%d  %s\n", kn[c], expect,
               bad ? "FAIL" : "ok");
    }

    /* 计时统一用“缺中间”这组（三档访存量完全相同）。 */
    build_case(a, n, (size_t)n / 2);
    printf("  单调用样本（%d 个，每样本只计一次调用）：\n", SAMPLES);
    p1_missing_force_kernel("scalar");
    time_kernel("scalar", a, n, lo, hi, 0);
    p1_missing_force_kernel("avx2");
    if (strcmp(p1_missing_kernel_name(), "avx2") == 0)
        time_kernel("avx2", a, n, lo, hi, 0);
    p1_missing_force_kernel("avx512");
    if (strcmp(p1_missing_kernel_name(), "avx512") == 0)
        time_kernel("avx512", a, n, lo, hi, 0);
    p1_missing_force_kernel(NULL);
    time_kernel("auto", a, n, lo, hi, 0);
    time_kernel("wrapper", a, n, lo, hi, 1);

    free(a);
    printf("  mismatches=%d\n", mismatches);
    return mismatches ? 1 : 0;
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    printf("missing_bench: 12 ms 单调用门槛，样本数=%d\n", SAMPLES);
    int rc = 0;
    rc |= run_scale(N1);
    rc |= run_scale(N2);
    printf("\n%s\n", rc ? "存在正确性失败" : "全部正确性核对通过");
    return rc;
}
