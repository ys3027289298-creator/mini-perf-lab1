#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "nextperm_fast.h"

#define ROWS 65536
#define N 16

static int pool[ROWS][N];
static int work[ROWS][N];
static uint32_t rng_state = 20261212u;

static uint32_t next_rand(void) {
    rng_state = rng_state * 1664525u + 1013904223u;
    return rng_state;
}

static void fill(int kind) {
    for (int r = 0; r < ROWS; r++) {
        for (int i = 0; i < N; i++) {
            switch (kind) {
            case 0: pool[r][i] = i; break;
            case 1: pool[r][i] = N - 1 - i; break;
            case 2: pool[r][i] = (int)(next_rand() % 1000000u); break;
            case 3: pool[r][i] = (int)(next_rand() % 4u); break;
            default: pool[r][i] = 5; break;
            }
        }
    }
}

static double tsc_hz(void) {
    struct timespec a, b;
    clock_gettime(CLOCK_MONOTONIC, &a);
    uint64_t t0 = __builtin_ia32_rdtsc();
    while (1) {
        clock_gettime(CLOCK_MONOTONIC, &b);
        long long ns = (long long)(b.tv_sec - a.tv_sec) * 1000000000LL + (b.tv_nsec - a.tv_nsec);
        if (ns > 200000000LL) break;
    }
    uint64_t t1 = __builtin_ia32_rdtsc();
    double sec = (double)(b.tv_sec - a.tv_sec) + 1e-9 * (double)(b.tv_nsec - a.tv_nsec);
    return (double)(t1 - t0) / sec;
}

static int cmp_double(const void *x, const void *y) {
    double a = *(const double *)x, b = *(const double *)y;
    return (a > b) - (a < b);
}

static double now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1e9 + (double)ts.tv_nsec;
}

static int differs(const int *a, const int *b) { return memcmp(a, b, sizeof(int) * N) != 0; }

static void self_check(void) {
    int fails = 0;
    for (int kind = 0; kind < 5; kind++) {
        fill(kind);
        for (int r = 0; r < ROWS; r++) {
            int got[N], ref[N];
            memcpy(got, pool[r], sizeof got);
            memcpy(ref, pool[r], sizeof ref);
            int r1 = np_next_permutation_16(got);
            int r2 = np_next_permutation_ref(ref, N);
            if (r1 != r2 || differs(got, ref)) {
                fails++;
                if (fails < 5) printf("  分布 %d 第 %d 行不一致\n", kind, r);
            }
        }
    }
    printf("内核与逐位参考对拍 %d 行 × 5 分布，mismatches=%d\n", ROWS, fails);
}

/* 单次延迟：每次调用前后各读一次 rdtsc，按 TSC 频率换算。
 * 同一行连续推进，输出按样本排序后的分位值。 */
static void report_single(const char *name, int kind, double hz) {
    enum { SAMPLES = 200000 };
    static double nsbuf[SAMPLES];
    fill(kind);
    memcpy(work, pool, sizeof pool);
    for (int k = 0; k < 5000; k++) np_next_permutation_16(work[k & (ROWS - 1)]);
    for (int k = 0; k < SAMPLES; k++) {
        int *row = work[(k * 31) & (ROWS - 1)];
        uint64_t t0 = __builtin_ia32_rdtsc();
        np_next_permutation_16(row);
        uint64_t t1 = __builtin_ia32_rdtsc();
        nsbuf[k] = (double)(t1 - t0) * 1e9 / hz;
    }
    qsort(nsbuf, SAMPLES, sizeof(double), cmp_double);
    double sum = 0;
    for (int k = 0; k < SAMPLES; k++) sum += nsbuf[k];
    printf("  %-16s mean %6.2f  p50 %6.2f  p95 %6.2f  p99 %6.2f  max %9.2f ns\n",
           name, sum / SAMPLES, nsbuf[SAMPLES / 2], nsbuf[(int)(SAMPLES * 0.95)],
           nsbuf[(int)(SAMPLES * 0.99)], nsbuf[SAMPLES - 1]);
}

/* 整批吞吐：一次处理 ROWS 行，用 clock_gettime 计整批，取多轮最小值。 */
static void report_batch(const char *name, int kind) {
    fill(kind);
    double best = 1e18;
    for (int round = 0; round < 40; round++) {
        memcpy(work, pool, sizeof pool);
        double t0 = now_ns();
        np_next_permutation_batch16(&work[0][0], ROWS);
        double t1 = now_ns();
        double per = (t1 - t0) / (double)ROWS;
        if (per < best) best = per;
    }
    printf("  %-16s 整批单行摊薄 %6.2f ns\n", name, best);
}

int main(void) {
    self_check();
    double hz = tsc_hz();
    printf("TSC %.3f GHz\n", hz / 1e9);
    printf("单次延迟（rdtsc，%d 个样本）\n", 200000);
    report_single("升序", 0, hz);
    report_single("完全逆序", 1, hz);
    report_single("随机不重复", 2, hz);
    report_single("窄域重复", 3, hz);
    report_single("全部相同", 4, hz);
    printf("整批吞吐（%d 行一次调用）\n", ROWS);
    report_batch("升序", 0);
    report_batch("完全逆序", 1);
    report_batch("随机不重复", 2);
    report_batch("窄域重复", 3);
    report_batch("全部相同", 4);
    return 0;
}
