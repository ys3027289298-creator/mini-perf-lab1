/*
 * p1_find_missing / p1_find_missing_fast 的正确性测试。
 *
 * 直接运行（经 make test-missing 构建）：
 *   ./build/plain/test_missing
 *
 * 覆盖：
 *   - n=0..120、7 个起点（含 0/1/负数/跨零附近）、每个 n 下每一个
 *     缺失位置（最小值/中间/最大值只是其中的 k=0/n/...）；
 *   - wrapper（p1_find_missing，契约形状走 XOR 快路径）、自动分派、
 *     强制 scalar/avx2/avx512、字节标记参考，四方结果一致；
 *   - 乱序输入不影响结果（XOR 与顺序无关）；
 *   - n=2 的题面点名情形；
 *   - w <= n / lo > hi 的错误约定返回 -1；w > n+1 时标记回退语义；
 *   - n=1,000,000 的中间缺失（尾部与大块路径）。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

#include "perf1.h"
#include "missing_fast.h"

static int g_fails = 0;
static long g_checks = 0;

static void check_eq_long(const char *what, long got, long expect) {
    g_checks++;
    if (got != expect) {
        g_fails++;
        printf("FAIL %s: got=%ld expect=%ld\n", what, got, expect);
    }
}

static void check_eq_int(const char *what, int got, int expect) {
    check_eq_long(what, (long)got, (long)expect);
}

/* 构造 [lo, lo+n] 挖掉偏移 k 的输入到 a（容量至少 n）。 */
static void build_hole(int *a, int n, int lo, int k) {
    for (int i = 0; i < n; i++)
        a[i] = lo + i + (i >= k ? 1 : 0);
}

static void lcg_shuffle(int *a, int n, unsigned seed) {
    unsigned s = seed;
    for (int i = n - 1; i > 0; i--) {
        s = s * 1103515245u + 12345u;
        int j = (int)(s % (unsigned)(i + 1));
        int t = a[i]; a[i] = a[j]; a[j] = t;
    }
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    printf("test_missing: 自动内核=%s\n", p1_missing_kernel_name());

    const int los[] = {0, 1, -1, 2, -3, 100, -100};
    const char *kernels[] = {"scalar", "avx2", "avx512"};
    enum { MAXN = 120 };
    int a[MAXN + 1];

    /* ---- 穷尽网格：每个位置都测，每条内核路径都对拍 ---- */
    for (int n = 0; n <= MAXN; n++) {
        for (size_t li = 0; li < sizeof(los) / sizeof(los[0]); li++) {
            int lo = los[li];
            int hi = lo + n;
            for (int k = 0; k <= n; k++) {
                build_hole(a, n, lo, k);
                int expect = lo + k;
                char tag[160];
                snprintf(tag, sizeof tag, "grid n=%d lo=%d k=%d", n, lo, k);

                check_eq_long(tag, p1_find_missing(a, (size_t)n, lo, hi),
                              expect);
                check_eq_int(tag,
                    p1_find_missing_fast((const int32_t *)a, (size_t)n,
                                         (int32_t)lo, (int32_t)hi),
                    expect);
                int ok = 0;
                int marker = p1_find_missing_marker(
                    (const int32_t *)a, (size_t)n,
                    (int32_t)lo, (int32_t)hi, &ok);
                if (!ok || marker != expect) {
                    g_fails++;
                    printf("FAIL marker %s: ok=%d got=%d expect=%d\n",
                           tag, ok, marker, expect);
                }
                for (size_t j = 0; j < sizeof(kernels) / sizeof(kernels[0]); j++) {
                    const char *actual = p1_missing_force_kernel(kernels[j]);
                    if (strcmp(actual, kernels[j]) != 0) continue; /* 不支持 */
                    int got = p1_find_missing_fast(
                        (const int32_t *)a, (size_t)n,
                        (int32_t)lo, (int32_t)hi);
                    check_eq_int(tag, got, expect);
                }
            }
        }
    }
    p1_missing_force_kernel(NULL);
    printf("  穷尽网格完成：n=0..%d × %zu 起点 × 全位置\n",
           MAXN, sizeof(los) / sizeof(los[0]));

    /* ---- 乱序：同一组数据洗牌后结果必须不变 ---- */
    int shuf[300];
    unsigned seeds[] = {1u, 7u, 42u, 20261212u};
    for (size_t s = 0; s < sizeof(seeds) / sizeof(seeds[0]); s++) {
        int n = 257, lo = -50, k = 123;
        build_hole(shuf, n, lo, k);
        lcg_shuffle(shuf, n, seeds[s]);
        check_eq_long("shuffled wrapper",
                      p1_find_missing(shuf, (size_t)n, lo, lo + n), lo + k);
        for (size_t j = 0; j < sizeof(kernels) / sizeof(kernels[0]); j++) {
            if (strcmp(p1_missing_force_kernel(kernels[j]), kernels[j]) != 0)
                continue;
            check_eq_int("shuffled forced",
                p1_find_missing_fast((const int32_t *)shuf, (size_t)n,
                                     (int32_t)lo, (int32_t)(lo + n)),
                lo + k);
        }
    }
    p1_missing_force_kernel(NULL);

    /* ---- 题面点名的 n=2 与边界约定 ---- */
    struct { int vals[3]; int n, lo, hi, expect; } n2[] = {
        {{2, 3, 0}, 2, 1, 3, 1}, {{1, 3, 0}, 2, 1, 3, 2},
        {{1, 2, 0}, 2, 1, 3, 3}, {{1, 2, 0}, 2, 0, 2, 0},
        {{0, 2, 0}, 2, 0, 2, 1}, {{0, 1, 0}, 2, 0, 2, 2},
        {{0, 1, 0}, 2, -1, 1, -1}, {{-1, 1, 0}, 2, -1, 1, 0},
        {{-1, 0, 0}, 2, -1, 1, 1}, {{-2, -1, 0}, 2, -3, -1, -3},
        {{-3, -1, 0}, 2, -3, -1, -2}, {{-3, -2, 0}, 2, -3, -1, -1},
    };
    for (size_t i = 0; i < sizeof(n2) / sizeof(n2[0]); i++) {
        check_eq_long("n=2",
                      p1_find_missing(n2[i].vals, (size_t)n2[i].n,
                                      n2[i].lo, n2[i].hi),
                      n2[i].expect);
    }
    int dup_shape[2] = {1, 2};
    check_eq_long("w<=n 返回 -1", p1_find_missing(dup_shape, 2, 1, 2), -1);
    check_eq_long("lo>hi 返回 -1", p1_find_missing(dup_shape, 2, 2, 1), -1);

    /* w > n+1：标记回退找第一个空位 */
    int few[1] = {2};
    check_eq_long("多空位回退 [1,5] 有2 -> 1",
                  p1_find_missing(few, 1, 1, 5), 1);
    int ms[4] = {1, 2, 4, 5};
    check_eq_long("多空位回退 [1,6] -> 3",
                  p1_find_missing(ms, 4, 1, 6), 3);

    /* ---- 百万级中间缺失（覆盖 SIMD 大块与尾部）---- */
    enum { BIG = 1000000 };
    static int big[BIG];
    build_hole(big, BIG, 0, BIG / 2);
    check_eq_long("n=1e6 middle wrapper",
                  p1_find_missing(big, (size_t)BIG, 0, BIG), BIG / 2);
    for (size_t j = 0; j < sizeof(kernels) / sizeof(kernels[0]); j++) {
        if (strcmp(p1_missing_force_kernel(kernels[j]), kernels[j]) != 0)
            continue;
        check_eq_int("n=1e6 middle forced",
            p1_find_missing_fast((const int32_t *)big, (size_t)BIG, 0, BIG),
            BIG / 2);
    }
    p1_missing_force_kernel(NULL);

    printf("test_missing: %ld 项检查，%d 项失败，最终内核=%s\n",
           g_checks, g_fails, p1_missing_kernel_name());
    if (g_fails == 0) printf("TEST_MISSING_C_OK\n");
    return g_fails ? 1 : 0;
}
