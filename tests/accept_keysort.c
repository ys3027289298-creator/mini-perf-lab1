/*
 * 题面五条验收的大规模驱动（经仓库正式 ABI p1_sort_by_key 调用，
 * 即 python/perf1.py 与外部 ctypes 评分会走到的同一个符号）。
 *
 * 用法：accept_keysort [threads=0 自动] [rounds=7]
 *
 * 每个布局在 2100 万条上：
 *   - 每轮重新生成乱序数据（避免命中"已升序"快路径），准备好
 *     keys/vals 后只对 p1_sort_by_key 本身计时；
 *   - 每轮结束做全量校验：keys 非降、(key,val) 配对回原记录、
 *     vals 是 0..n-1 的置换、重复键段内 vals 严格递增（稳定性）；
 *   - 全等 / 已升序两档额外要求 vals 原样不动（C3 快路径契约）；
 *   - 报告 best/median/全部样本，best <= 57ms 为硬门槛（C5）。
 * 最后补一个 4200 万重复键的正确性-only 翻倍回归（题面"规模翻倍
 * 之后串得更多"），不设计时门槛。
 */
#include "perf1.h"
#include "keysort_fast.h"

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define N_TARGET 21000000u
#define SLO_MS   57.0

static int g_fails = 0;

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1000.0 + (double)ts.tv_nsec / 1.0e6;
}

static uint64_t g_rng = 0x123456789abcdef0ULL;
static uint32_t rnd32(void) {
    g_rng ^= g_rng << 13;
    g_rng ^= g_rng >> 7;
    g_rng ^= g_rng << 17;
    return (uint32_t)(g_rng >> 32);
}

enum { LAY_RANDOM = 0, LAY_DUPS4096 = 1, LAY_EQUAL = 2,
       LAY_SORTED = 3, LAY_REVERSED = 4, LAY_DUPS1M = 5 };

static const char *lay_name(int mode) {
    switch (mode) {
        case LAY_RANDOM:  return "random-full-int";
        case LAY_DUPS4096: return "dups-mod-4096";
        case LAY_EQUAL:   return "all-equal";
        case LAY_SORTED:  return "already-sorted";
        case LAY_REVERSED: return "reversed";
        default:          return "dups-mod-1m";
    }
}

/* 生成布局到 dst（调用方保证容量 n）。 */
static void generate(int mode, int *dst, size_t n) {
    switch (mode) {
        case LAY_RANDOM:
            for (size_t i = 0; i < n; i++) dst[i] = (int)rnd32();
            break;
        case LAY_DUPS4096:
            for (size_t i = 0; i < n; i++) dst[i] = (int)(rnd32() % 4096u);
            break;
        case LAY_DUPS1M:
            for (size_t i = 0; i < n; i++) dst[i] = (int)(rnd32() % 1000000u);
            break;
        case LAY_EQUAL:
            for (size_t i = 0; i < n; i++) dst[i] = 7;
            break;
        case LAY_SORTED:
            for (size_t i = 0; i < n; i++) dst[i] = (int)i;
            break;
        case LAY_REVERSED:
            for (size_t i = 0; i < n; i++) dst[i] = (int)(n - 1 - i);
            break;
    }
}

/* 全量契约校验。返回 0 成功，否则返回首个错误位置（负值编码类别）。 */
static long verify_all(const int *orig, const int *keys, const int *vals,
                       size_t n, int identity_required, unsigned char *seen) {
    for (size_t i = 1; i < n; i++)
        if (keys[i - 1] > keys[i]) return (long)i + 1; /* 1..n: 非升序 */
    memset(seen, 0, n);
    for (size_t i = 0; i < n; i++) {
        int v = vals[i];
        if (v < 0 || (size_t)v >= n) return -(long)i - 100;
        if (seen[(size_t)v]) return -(long)i - 200; /* vals 重复 => 非置换 */
        seen[(size_t)v] = 1;
        if (keys[i] != orig[v]) return -(long)i - 300; /* 配对错位 */
        if (i > 0 && keys[i] == keys[i - 1] && vals[i] < vals[i - 1])
            return -(long)i - 400; /* 同键顺序反转 => 不稳定 */
        if (identity_required && v != (int)i) return -(long)i - 500;
    }
    return 0;
}

static int cmp_double(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

/* 跑一个布局：rounds 轮全新数据计时 + 每轮全量校验；gate_ms<0 表示不计时门槛。 */
static void run_layout(int mode, size_t n, int rounds, double gate_ms,
                       int do_timing) {
    int *keys = (int *)malloc(n * sizeof(int));
    int *vals = (int *)malloc(n * sizeof(int));
    int *orig = (int *)malloc(n * sizeof(int));
    unsigned char *seen = (unsigned char *)malloc(n);
    double *samples = (double *)malloc((size_t)rounds * sizeof(double));
    if (!keys || !vals || !orig || !seen || !samples) {
        printf("ACCEPT %s n=%zu ALLOC-FAIL\n", lay_name(mode), n);
        g_fails++;
        free(keys); free(vals); free(orig); free(seen); free(samples);
        return;
    }

    int identity = (mode == LAY_EQUAL || mode == LAY_SORTED);

    /* 热身一轮（同时让内核复用的打包缓冲完成首次分配/缺页）。 */
    generate(mode, orig, n);
    memcpy(keys, orig, n * sizeof(int));
    for (size_t i = 0; i < n; i++) vals[i] = (int)i;
    p1_sort_by_key(keys, vals, n);
    long vr = verify_all(orig, keys, vals, n, identity, seen);
    if (vr != 0) {
        printf("ACCEPT %s warmup VERIFY-FAIL code=%ld\n", lay_name(mode), vr);
        g_fails++;
    }

    double best = 1e9, sum = 0;
    for (int r = 0; r < rounds; r++) {
        generate(mode, orig, n);
        memcpy(keys, orig, n * sizeof(int));
        for (size_t i = 0; i < n; i++) vals[i] = (int)i;

        double t0 = now_ms();
        p1_sort_by_key(keys, vals, n);
        double dt = now_ms() - t0;
        samples[r] = dt;
        if (dt < best) best = dt;
        sum += dt;

        long rc = verify_all(orig, keys, vals, n, identity, seen);
        if (rc != 0) {
            printf("ACCEPT %s round=%d VERIFY-FAIL code=%ld dt=%.2f\n",
                   lay_name(mode), r, rc, dt);
            g_fails++;
            break;
        }
    }

    double median = best;
    if (rounds > 0) {
        double *srt = (double *)malloc((size_t)rounds * sizeof(double));
        if (srt) {
            memcpy(srt, samples, (size_t)rounds * sizeof(double));
            qsort(srt, (size_t)rounds, sizeof(double), cmp_double);
            median = srt[rounds / 2];
            free(srt);
        }
    }
    printf("ACCEPT layout=%-18s n=%zu rounds=%d threads=%d best=%6.2f median=%6.2f "
           "mean=%6.2f slo=%.0fms",
           lay_name(mode), n, rounds, ks_threads(), best, median,
           rounds ? sum / rounds : 0.0, SLO_MS);
    if (do_timing && best > gate_ms) {
        printf(" GATE-FAIL(best>%.0f)", gate_ms);
        g_fails++;
    } else if (do_timing) {
        printf(" GATE-OK");
    }
    printf(" samples=");
    for (int r = 0; r < rounds; r++) printf("%.1f%s", samples[r], r + 1 < rounds ? "," : "");
    printf("\n");

    free(keys); free(vals); free(orig); free(seen); free(samples);
}

int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IONBF, 0);
    int threads = (argc > 1) ? atoi(argv[1]) : 0;
    int rounds = (argc > 2) ? atoi(argv[2]) : 7;
    if (rounds < 1) rounds = 1;
    if (threads > 0) ks_set_threads(threads);

    printf("accept_keysort kernel=%s effective_threads=%d n_target=%u slo=%.0fms\n",
           ks_kernel_name(), ks_threads(), N_TARGET, SLO_MS);

    /* C1/C2/C3/C5：五种 21M 布局，每轮全新数据 + 全量校验 + 计时门槛。 */
    int modes[] = {LAY_RANDOM, LAY_DUPS4096, LAY_EQUAL, LAY_SORTED, LAY_REVERSED};
    for (unsigned i = 0; i < sizeof(modes) / sizeof(modes[0]); i++)
        run_layout(modes[i], N_TARGET, rounds, SLO_MS, 1);

    /* 重复键百万值域再加一档（桶窗口选择的中间形态）。 */
    run_layout(LAY_DUPS1M, N_TARGET, rounds < 3 ? rounds : 3, SLO_MS, 1);

    /* 题面"规模翻倍之后串得更多"：4200 万重复键，只做正确性翻倍回归。 */
    run_layout(LAY_DUPS4096, N_TARGET * 2, 1, -1.0, 0);

    printf("accept_keysort: fails=%d\n", g_fails);
    return g_fails ? 1 : 0;
}
