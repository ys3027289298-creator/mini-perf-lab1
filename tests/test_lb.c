/*
 * lb_fast 的 C 级正确性测试：所有路径与逐元素线性 lower_bound 对拍。
 * 直接 `make test-lb` 或编译后运行；MODE=asan 时同样适用（规模克制）。
 */
#include "lb_fast.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <limits.h>

static int g_fails = 0;
static unsigned g_seed = 20261211u;

static unsigned xr(void) {
    unsigned x = g_seed;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    g_seed = x;
    return x;
}

static long linear_lb(const int *a, size_t n, int key) {
    for (size_t i = 0; i < n; i++)
        if (a[i] >= key) return (long)i;
    return (long)n;
}

static int cmp_int(const void *x, const void *y) {
    int a = *(const int *)x, b = *(const int *)y;
    return (a > b) - (a < b);
}

static void check_eq(long got, long want, const char *what,
                     size_t n, int key) {
    if (got != want) {
        printf("  FAIL %s n=%zu key=%d got=%ld want=%ld\n",
               what, n, key, got, want);
        g_fails++;
    }
}

/* 对一张已排序表跑全套 key：边界值、表内每个不同值附近、随机 key。 */
static void exercise(const int *a, size_t n, const char *dist) {
    lb_index_t *ix = lb_index_build_i32(a, n);
    if (!ix) { printf("  FAIL build index n=%zu (%s)\n", n, dist); g_fails++; return; }
    if (lb_index_n(ix) != n) { printf("  FAIL index_n\n"); g_fails++; }

    /* 收集待查 key：极端值 + 若干表内值 + 随机 */
    enum { NK = 400 };
    int keys[NK];
    size_t nk = 0;
    keys[nk++] = INT_MIN;
    keys[nk++] = INT_MAX;
    keys[nk++] = -1000000000;
    keys[nk++] = 1000000000;
    if (n) {
        keys[nk++] = a[0];
        keys[nk++] = a[n - 1];
        keys[nk++] = a[n / 2];
        /* 每个元素都当 key 太贵时，抽 64 个位置 */
        for (int t = 0; t < 64 && n; t++) {
            size_t p = (size_t)((uint64_t)t * n / 64);
            keys[nk++] = a[p];
            if (a[p] > INT_MIN) keys[nk++] = a[p] - 1;
            if (a[p] < INT_MAX) keys[nk++] = a[p] + 1;
        }
    }
    while (nk < NK) keys[nk++] = (int)(xr() % 2000001u) - 1000000;

    uint64_t batch_out[NK];
    lb_lower_bound_batch_i32(a, n, keys, nk, batch_out);
    uint64_t idx_out[NK];
    lb_index_batch_i32(ix, keys, nk, idx_out);

    for (size_t k = 0; k < nk; k++) {
        long want = linear_lb(a, n, keys[k]);
        long d = (long)lb_lower_bound_i32(a, n, keys[k]);
        long id = (long)lb_index_lower_bound(ix, keys[k]);
        check_eq(d, want, "plain", n, keys[k]);
        check_eq(id, want, "index", n, keys[k]);
        check_eq((long)batch_out[k], want, "plain-batch", n, keys[k]);
        check_eq((long)idx_out[k], want, "index-batch", n, keys[k]);
        /* 不变量：返回位置上的值确实 >= key，且前一个值 < key（位置 0/n 除外） */
        size_t p = (size_t)want;
        if (p < n && a[p] < keys[k]) { printf("  FAIL invariant ge n=%zu key=%d p=%zu\n", n, keys[k], p); g_fails++; }
        if (p > 0 && a[p - 1] >= keys[k]) { printf("  FAIL invariant prev n=%zu key=%d p=%zu\n", n, keys[k], p); g_fails++; }
    }

    /* 批量与单查一致性（再用一批随机 key） */
    enum { M = 2000 };
    int rk[M]; uint64_t ro[M], io[M];
    for (int i = 0; i < M; i++) rk[i] = (int)(xr() ^ (xr() << 1)) ; /* 宽范围 */
    lb_lower_bound_batch_i32(a, n, rk, M, ro);
    lb_index_batch_i32(ix, rk, M, io);
    for (int i = 0; i < M; i++) {
        long want = linear_lb(a, n, rk[i]);
        check_eq((long)ro[i], want, "plain-batch-rand", n, rk[i]);
        check_eq((long)io[i], want, "index-batch-rand", n, rk[i]);
    }
    lb_index_free(ix);
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    const size_t sizes[] = {0, 1, 2, 3, 31, 32, 33, 63, 64, 65, 127, 128, 129,
                            255, 256, 257, 1000, 2000, 2047, 2048, 2049,
                            4096, 10000, 50000, 200000};
    enum { ND = 7 };
    for (unsigned si = 0; si < sizeof(sizes) / sizeof(sizes[0]); si++) {
        size_t n = sizes[si];
        int *a = (int *)malloc((n ? n : 1) * sizeof(int));
        /* 分布 0：严格递增 */
        for (size_t i = 0; i < n; i++) a[i] = (int)i - (int)(n / 2);
        exercise(a, n, "strict");
        /* 分布 1：窄域随机（大量重复），排序 */
        for (size_t i = 0; i < n; i++) a[i] = (int)(xr() % 7) - 3;
        qsort(a, n, sizeof(int), cmp_int);
        exercise(a, n, "narrow-dup");
        /* 分布 2：全范围随机，排序 */
        for (size_t i = 0; i < n; i++) {
            uint32_t v = xr(); v = (v << 16) | (xr() & 0xffffu);
            a[i] = (int)v;
        }
        qsort(a, n, sizeof(int), cmp_int);
        exercise(a, n, "full-rand");
        /* 分布 3：全相等 */
        for (size_t i = 0; i < n; i++) a[i] = 42;
        exercise(a, n, "equal");
        /* 分布 4：模 1000 的仓库模板数据（lab 基线同款），排序 */
        for (size_t i = 0; i < n; i++) a[i] = (int)((i * 37u) % 1000u);
        qsort(a, n, sizeof(int), cmp_int);
        exercise(a, n, "mod37");
        /* 分布 5：分段常数（块内重复） */
        for (size_t i = 0; i < n; i++) a[i] = (int)(i / 16) * 10;
        exercise(a, n, "runs");
        /* 分布 6：极端两端 */
        for (size_t i = 0; i < n; i++) a[i] = (i & 1) ? INT_MAX : INT_MIN;
        qsort(a, n, sizeof(int), cmp_int);
        exercise(a, n, "extremes");
        free(a);
        if (g_fails) { printf("已出现 %d 个失败，提前终止\n", g_fails); return 1; }
        printf("n=%7zu  7 种分布全套对拍通过\n", n);
    }

    /* 显式语义用例：key 比所有元素大都必须返回 n（末尾） */
    {
        int a[5] = {1, 2, 3, 4, 5};
        lb_index_t *ix = lb_index_build_i32(a, 5);
        size_t p1 = lb_lower_bound_i32(a, 5, 999);
        size_t p2 = lb_index_lower_bound(ix, 999);
        uint64_t out[1]; int k = 999;
        lb_index_batch_i32(ix, &k, 1, out);
        if (p1 != 5 || p2 != 5 || out[0] != 5) {
            printf("  FAIL key>all: plain=%zu index=%zu batch=%llu (want 5)\n",
                   p1, p2, (unsigned long long)out[0]); g_fails++;
        } else {
            printf("key 大于所有元素 -> 返回末尾 n=5 ✓\n");
        }
        lb_index_free(ix);
    }

    /* 空表 */
    {
        lb_index_t *ix = lb_index_build_i32(NULL, 0);
        if (!ix || lb_index_lower_bound(ix, 1) != 0) {
            printf("  FAIL empty table\n"); g_fails++;
        } else {
            printf("空表 -> 0 ✓\n");
        }
        lb_index_free(ix);
    }

    printf("test_lb: fails=%d\n", g_fails);
    return g_fails ? 1 : 0;
}
