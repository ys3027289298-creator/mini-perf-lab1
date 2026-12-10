/* ub_bench.c —— p1_upper_bound 验收基准
 *
 * 输出机器可解析的 ROW 行，由 bench/accept_upper_bound.py 核对验收线：
 *   ROW n=<规模> lin_ns=<线性单次纳秒> bin_ns=<二分单次纳秒> \
 *       speedup=<加速比> batch_ms=<一万次整批毫秒> allocs=<批内堆申请次数> ...
 *
 * 堆申请计数：链接时 --wrap=malloc/calloc/realloc，批量段前后清零读取。
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <time.h>
#include <limits.h>
#include <string.h>
#include "perf1.h"

/* ---- ld --wrap：把所有堆分配拦下来计数 ---- */
void *__real_malloc(size_t);
void *__real_calloc(size_t, size_t);
void *__real_realloc(void *, size_t);
static unsigned long g_allocs;
void *__wrap_malloc(size_t s)   { g_allocs++; return __real_malloc(s); }
void *__wrap_calloc(size_t n, size_t s) { g_allocs++; return __real_calloc(n, s); }
void *__wrap_realloc(void *p, size_t s) { g_allocs++; return __real_realloc(p, s); }

static uint64_t rng_state = 0x123456789abcdef0ULL;
static uint64_t xrng(void) {
    uint64_t x = rng_state;
    x ^= x << 13; x ^= x >> 7; x ^= x << 17;
    rng_state = x;
    return x;
}

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec * 1e-9;
}

static double min_of(const double *v, int k) {
    double m = v[0];
    for (int i = 1; i < k; i++) if (v[i] < m) m = v[i];
    return m;
}

/* 旧实现：线性扫描，作为参照系与正确性对照 */
static size_t ub_ref(const int *a, size_t n, int key) {
    for (size_t i = 0; i < n; i++) if (a[i] > key) return i;
    return n;
}

static int cmp_int(const void *a, const void *b) {
    int x = *(const int *)a, y = *(const int *)b;
    return (x > y) - (x < y);
}

/* 小规模穷举：随机数组排序后，对每个可能的 key 与线性参照逐一比对 */
static int exhaustive_check(void) {
    enum { M = 300 };
    int a[M], b[M];
    for (int i = 0; i < M; i++) a[i] = (int)(xrng() % 41) - 20; /* 大量重复 */
    memcpy(b, a, sizeof a);
    qsort(b, M, sizeof(int), cmp_int);
    for (int key = b[0] - 2; key <= b[M - 1] + 2; key++) {
        if (p1_upper_bound(b, M, key) != (long)ub_ref(b, M, key)) {
            printf("EXHAUSTIVE fail key=%d\n", key);
            return 0;
        }
    }
    if (p1_upper_bound(b, 0, 0) != 0) { printf("EXHAUSTIVE fail empty\n"); return 0; }
    if (p1_upper_bound(b, M, INT_MIN) != 0) { printf("EXHAUSTIVE fail INT_MIN\n"); return 0; }
    if (p1_upper_bound(b, M, INT_MAX) != M) { printf("EXHAUSTIVE fail INT_MAX\n"); return 0; }
    /* 要找的值比所有元素都小时必须返回开头 */
    if (p1_upper_bound(b, M, b[0] - 1) != 0) { printf("EXHAUSTIVE fail smaller-than-all\n"); return 0; }
    printf("EXHAUSTIVE ok\n");
    return 1;
}

#define BATCH_N 10000
#define R_BIN   9
#define R_LIN   3

int main(void) {
    setbuf(stdout, NULL);
    if (!exhaustive_check()) return 1;

    const size_t scales[] = {10000, 100000, 1000000, 10000000, 100000000};
    int fails = 0;

    for (size_t si = 0; si < sizeof(scales) / sizeof(scales[0]); si++) {
        size_t n = scales[si];
        int *a = malloc(n * sizeof(int));
        if (!a) { printf("ROW n=%zu alloc-failed\n", n); return 2; }
        for (size_t i = 0; i < n; i++) a[i] = (int)(i / 3); /* 升序且带重复段 */

        int lo = a[0] - 5;
        int *keys = malloc(BATCH_N * sizeof(int));
        long *out = malloc(BATCH_N * sizeof(long));
        /* 上界在服务端索引路径上的典型负载：要找的值集中在数组上半区，
         * 线性扫描拿不到提前返回红利；每 100 个里掺 1 个比所有元素都小的边界值。 */
        int half = a[0] + (int)(((long long)a[n - 1] - a[0]) / 2);
        unsigned hi_span = (unsigned)(a[n - 1] - half + 6);
        for (int i = 0; i < BATCH_N; i++) {
            if (i % 100 == 0) keys[i] = lo;
            else keys[i] = half + (int)(xrng() % hi_span);
        }

        /* 正确性：小规模全量对照；大规模 O(1) 不变量 + 批量与逐个一致性 */
        int checks_ok = 1;
        if (n <= 10000) {
            for (int i = 0; i < BATCH_N; i++)
                if (p1_upper_bound(a, n, keys[i]) != (long)ub_ref(a, n, keys[i])) { checks_ok = 0; break; }
        } else {
            for (int i = 0; i < 64; i++) {
                long r = p1_upper_bound(a, n, keys[i]);
                if (r < 0 || (size_t)r > n) { checks_ok = 0; break; }
                if (r > 0 && a[r - 1] > keys[i]) { checks_ok = 0; break; }
                if ((size_t)r < n && a[r] <= keys[i]) { checks_ok = 0; break; }
            }
        }
        if (p1_upper_bound(a, n, a[0] - 1) != 0) checks_ok = 0;       /* 比所有元素小 → 开头 */
        if (p1_upper_bound(a, n, a[n - 1] + 1) != (long)n) checks_ok = 0;

        g_allocs = 0;
        p1_upper_bound_batch(a, n, keys, BATCH_N, out);
        unsigned long batch_allocs = g_allocs;
        for (int i = 0; i < BATCH_N; i++)
            if (out[i] != p1_upper_bound(a, n, keys[i])) { checks_ok = 0; break; }

        /* 二分单次：BATCH_N 次计时块，取最优 */
        double tb[R_BIN];
        for (int r = 0; r < R_BIN; r++) {
            double t0 = now_s();
            long sink = 0;
            for (int i = 0; i < BATCH_N; i++) sink += p1_upper_bound(a, n, keys[i]);
            double t1 = now_s();
            tb[r] = (t1 - t0) / BATCH_N;
            if (sink == -12345) printf("x");
        }
        double bin_ns = min_of(tb, R_BIN) * 1e9;

        /* 整批一万次 */
        double tbatch[R_BIN];
        for (int r = 0; r < R_BIN; r++) {
            double t0 = now_s();
            p1_upper_bound_batch(a, n, keys, BATCH_N, out);
            tbatch[r] = now_s() - t0;
        }
        double batch_ms = min_of(tbatch, R_BIN) * 1e3;

        /* 线性参照：自适应次数，封顶总比较量约 3e8 */
        size_t lin_calls = n;
        size_t cap = 300000000UL / n;
        if (cap < lin_calls) lin_calls = cap;
        if (lin_calls < 3) lin_calls = 3;
        double tl[R_LIN];
        for (int r = 0; r < R_LIN; r++) {
            double t0 = now_s();
            long sink = 0;
            for (size_t i = 0; i < lin_calls; i++) sink += (long)ub_ref(a, n, keys[i % BATCH_N]);
            tl[r] = (now_s() - t0) / (double)lin_calls;
            if (sink == -12345) printf("x");
        }
        double lin_ns = min_of(tl, R_LIN) * 1e9;
        double speedup = lin_ns / bin_ns;

        printf("ROW n=%zu lin_ns=%.1f bin_ns=%.1f speedup=%.1f "
               "batch_ms=%.3f allocs=%lu lin_calls=%zu checks=%s\n",
               n, lin_ns, bin_ns, speedup, batch_ms, batch_allocs, lin_calls,
               checks_ok ? "ok" : "FAIL");
        if (!checks_ok) fails++;

        free(keys); free(out); free(a);
    }

    printf(fails ? "SUMMARY fail=%d\n" : "SUMMARY ok\n", fails);
    return fails ? 1 : 0;
}
