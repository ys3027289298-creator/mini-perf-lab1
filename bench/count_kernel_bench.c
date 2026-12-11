/*
 * 区间计数内核基准：16M 个 int32，五种数据分布，逐项打印耗时并当场
 * 与逐个比较的参考实现核对结果。
 *
 * 计时口径：
 *   - 数据在计时之外生成；
 *   - 每个配置跑 warm + 多轮，取最小耗时（min 反映无干扰的能力上界）；
 *   - "全落区间内 / 全落区间外"通过数据决定，而不是改判定式。
 */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <time.h>

#include "count_fast.h"

static double now_s(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec + (double)t.tv_nsec * 1e-9;
}

static uint64_t rng_state = 88172645463325252ULL; /* xorshift64 */
static inline uint64_t rng_next(void) {
    uint64_t x = rng_state;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    rng_state = x;
    return x;
}

typedef struct {
    const char *name;
    int lo, hi;
    /* 返回第 i 个元素 */
    int32_t (*gen)(size_t i, int lo, int hi);
} case_t;

static int32_t gen_mixed(size_t i, int lo, int hi) { (void)i; (void)lo; (void)hi; return (int32_t)(rng_next() % 1001u); }
static int32_t gen_all_in(size_t i, int lo, int hi) { (void)i; return lo + (int32_t)(rng_next() % (uint64_t)(hi - lo + 1)); }
static int32_t gen_all_out(size_t i, int lo, int hi) { (void)i; (void)lo; return hi + 1 + (int32_t)(rng_next() % 1000000u); }
static int32_t gen_below(size_t i, int lo, int hi) { (void)i; (void)hi; return lo - 1 - (int32_t)(rng_next() % 1000000u); }
static int32_t gen_extremes(size_t i, int lo, int hi) {
    (void)i; (void)lo; (void)hi;
    return (int32_t)(rng_next() >> 63) ? INT32_MIN : INT32_MAX;
}
static int32_t gen_full(size_t i, int lo, int hi) { (void)i; (void)lo; (void)hi; return (int32_t)rng_next(); }

static double bench_min(size_t (*fn)(const int32_t *, size_t, int32_t, int32_t),
                        const int32_t *a, size_t n, int32_t lo, int32_t hi,
                        size_t *out, int rounds) {
    double best = 1e30;
    for (int r = 0; r < rounds; r++) {
        double t0 = now_s();
        size_t c = fn(a, n, lo, hi);
        double t1 = now_s();
        *out = c;
        if (t1 - t0 < best) best = t1 - t0;
    }
    return best;
}

int main(int argc, char **argv) {
    size_t n = 16000000;
    if (argc > 1) {
        char *end = NULL;
        unsigned long long v = strtoull(argv[1], &end, 10);
        if (end && *end == '\0' && v > 0) n = (size_t)v;
    }

    int32_t *a = (int32_t *)aligned_alloc(64, n * sizeof(int32_t));
    if (!a) { perror("aligned_alloc"); return 1; }

    int lo = 100, hi = 200;
    case_t cases[] = {
        {"mixed",      lo, hi, gen_mixed},
        {"all-in",     lo, hi, gen_all_in},
        {"all-out",    lo, hi, gen_all_out},
        {"all-below",  lo, hi, gen_below},
        {"extremes",   lo, hi, gen_extremes},
        {"full-domain", INT32_MIN, INT32_MAX, gen_full},
        {"one-sided",  lo, INT32_MAX, gen_mixed},
    };
    size_t ncase = sizeof(cases) / sizeof(cases[0]);

    printf("kernel=%s n=%zu\n", cf_count_kernel_name(), n);
    printf("%-13s %12s %12s %12s %8s\n",
           "case", "count", "naive(ms)", "simd(ms)", "speedup");
    int bad = 0;
    for (size_t k = 0; k < ncase; k++) {
        rng_state = 88172645463325252ULL; /* 每档同一份数据 */
        for (size_t i = 0; i < n; i++) a[i] = cases[k].gen(i, cases[k].lo, cases[k].hi);

        /* 强制各条已编译路径分别对拍，确保掩码/尾部处理逐位正确 */
        static const char *forced[] = {"scalar", "avx2", "avx512"};
        size_t c_ref = cf_count_range_naive(a, n, cases[k].lo, cases[k].hi);
        size_t c_simd = 0;
        for (size_t f = 0; f < sizeof(forced) / sizeof(forced[0]); f++) {
            cf_count_force_kernel(forced[f]);
            size_t got = cf_count_range_i32(a, n, cases[k].lo, cases[k].hi);
            if (got != c_ref) {
                printf("  %s 在 %s 下结果 %zu != %zu\n",
                       cases[k].name, cf_count_kernel_name(), got, c_ref);
                bad++;
            }
            if (f == sizeof(forced) / sizeof(forced[0]) - 1) c_simd = got;
        }
        cf_count_force_kernel(NULL); /* 恢复运行时自动选择 */

        size_t c_naive = 0;
        double t_naive = bench_min(cf_count_range_naive, a, n, cases[k].lo, cases[k].hi, &c_naive, 5);
        double t_simd = bench_min(cf_count_range_i32, a, n, cases[k].lo, cases[k].hi, &c_simd, 7);
        if (c_naive != c_ref || c_simd != c_ref) bad++;
        printf("%-13s %12zu %12.2f %12.2f %7.2fx%s\n",
               cases[k].name, c_simd, t_naive * 1e3, t_simd * 1e3,
               t_naive / t_simd, (c_naive == c_ref && c_simd == c_ref) ? "" : "  MISMATCH");
    }

    free(a);

    /* 冷缓存：用一块大于 L3 的缓冲冲刷后立刻计数 */
    {
        const size_t evict = 96ull * 1024 * 1024;
        unsigned char *ev = (unsigned char *)aligned_alloc(64, evict);
        int32_t *m = (int32_t *)aligned_alloc(64, n * sizeof(int32_t));
        if (ev && m) {
            for (size_t i = 0; i < n; i++) m[i] = (int32_t)(rng_next() % 1001u);
            memset(ev, 0, evict);
            double best = 1e30;
            size_t c = 0;
            for (int r = 0; r < 7; r++) {
                volatile unsigned long sink = 0;
                for (size_t i = 0; i < evict; i += 64) sink += ev[i];
                (void)sink;
                double t0 = now_s();
                c = cf_count_range_i32(m, n, lo, hi);
                double t1 = now_s();
                if (t1 - t0 < best) best = t1 - t0;
            }
            printf("cold-cache (evict %zu MiB): count=%zu  %.2f ms\n",
                   evict >> 20, c, best * 1e3);
        }
        free(ev);
        free(m);
    }

    printf("mismatches=%d\n", bad);
    return bad ? 1 : 0;
}
