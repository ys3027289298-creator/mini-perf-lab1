/*
 * test_rs.c —— 区间和前缀引擎的 C 侧正确性测试。
 *
 * 对拍三层参考：
 *   1) p1_rs_ref_sum  本模块的朴素顺序 int64 累加；
 *   2) p1_range_sum    仓库旧基线（long 累加 + 越界/空区间返回 0）；
 *   3) 手工固定向量的已知值。
 * 覆盖：空区间、n=0/1、负数/混合符号、INT32 边界值、批量接口、
 *       大 n 下前缀跨过 int32 但仍精确落在 int64。
 * 退出码非 0 表示失败。
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include "perf1.h"
#include "p1_rs.h"

static int fails = 0;
static int checks = 0;

static void check_int64(const char *name, int64_t got, int64_t want) {
    checks++;
    if (got != want) {
        printf("  FAIL %s: got=%lld want=%lld\n", name,
               (long long)got, (long long)want);
        fails++;
    }
}

static uint32_t rng_state = 0x12345678u;
static uint32_t xr(void) {
    uint32_t x = rng_state;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    rng_state = x;
    return x;
}

/* 对一个数组枚举全部 [l,r)：与两个朴素参考逐一比较，含空区间与非法端点。 */
static void exhaust_compare(const int *a, size_t n, const char *tag) {
    p1_rs_table *t = p1_rs_build(a, n);
    if (!t) { printf("  FAIL [%s] build NULL\n", tag); fails++; return; }

    for (size_t l = 0; l <= n; l++) {
        for (size_t r = l; r <= n; r++) {   /* r>=l，含 l==r 空区间 */
            int64_t got = p1_rs_query(t, l, r);
            int64_t ref = p1_rs_ref_sum(a, l, r);
            long old = p1_range_sum((int *)a, n, l, r);
            char name[128];
            snprintf(name, sizeof name, "%s [%zu,%zu)", tag, l, r);
            check_int64(name, got, ref);
            check_int64(name, got, (int64_t)old);
        }
    }
    /* 非法端点：旧基线与新接口都必须返回 0（不崩溃、不夹取）。 */
    size_t bad_l[][2] = {
        {0, n + 1}, {n, n + 5}, {1, n + 1}, {n + 1, n + 2},
    };
    for (size_t i = 0; i < sizeof bad_l / sizeof bad_l[0]; i++) {
        size_t l = bad_l[i][0], r = bad_l[i][1];
        check_int64("out-of-range query", p1_rs_query(t, l, r), 0);
        check_int64("out-of-range old",
                    (int64_t)p1_range_sum((int *)a, n, l, r), 0);
    }
    /* l>r 的退化区间。 */
    if (n >= 2) check_int64("reversed query", p1_rs_query(t, 3, 2), 0);

    /* 批量接口与逐次查询一致。 */
    enum { K = 257 };
    size_t lo[K], hi[K];
    int64_t out[K], qref[K];
    for (int i = 0; i < K; i++) {
        lo[i] = xr() % (n + 1);
        hi[i] = xr() % (n + 1);
        if (lo[i] > hi[i]) { size_t tmp = lo[i]; lo[i] = hi[i]; hi[i] = tmp; }
        qref[i] = p1_rs_query(t, lo[i], hi[i]);
    }
    size_t got_k = p1_rs_batch(t, lo, hi, K, out);
    checks++;
    if (got_k != K) { printf("  FAIL batch returns %zu != %d\n", got_k, K); fails++; }
    for (int i = 0; i < K; i++) check_int64("batch item", out[i], qref[i]);

    p1_rs_free(t);
    /* free 后再 free 一次不应有问题（实现是 free(NULL 风格的同块指针，
     * 这里只验证正常生命周期；重复 free 不在契约内）。 */
}

int main(void) {
    setbuf(stdout, NULL);
    printf("== test_rs: 区间和前缀引擎正确性 ==\n");

    /* 1) 手工固定向量：已知前缀与区间和。 */
    {
        int a[6] = {1, -2, 3, -4, 5, 6};
        p1_rs_table *t = p1_rs_build(a, 6);
        check_int64("fixed total", p1_rs_query(t, 0, 6), 9);   /* 1-2+3-4+5+6 */
        check_int64("fixed [1,4)", p1_rs_query(t, 1, 4), -3); /* -2+3-4 */
        check_int64("fixed [3,6)", p1_rs_query(t, 3, 6), 7);  /* -4+5+6 */
        check_int64("empty [2,2)", p1_rs_query(t, 2, 2), 0);
        check_int64("empty at end [6,6)", p1_rs_query(t, 6, 6), 0);
        check_int64("single positive", p1_rs_query(t, 4, 5), 5);
        check_int64("single negative", p1_rs_query(t, 3, 4), -4);
        /* 逻辑堆占用 = 头部（句柄两字段）+ (n+1) 个 int64 前缀；
         * 不透明类型不在此 sizeof，只校验前缀主体与一个合理头部上界。 */
        size_t got_bytes = p1_rs_bytes(t);
        size_t prefix_bytes = (6 + 1) * sizeof(int64_t);
        checks++;
        if (got_bytes < prefix_bytes || got_bytes > prefix_bytes + 64) {
            printf("  FAIL bytes=%zu，期望前缀 %zu + 头部(<=64)\n",
                   got_bytes, prefix_bytes);
            fails++;
        }
        p1_rs_free(t);
    }

    /* 2) 空数组与单元素。 */
    {
        p1_rs_table *t0 = p1_rs_build(NULL, 0);
        checks++;
        if (t0 == NULL) { printf("  FAIL build(NULL,0)\n"); fails++; }
        else {
            check_int64("n=0 [0,0)", p1_rs_query(t0, 0, 0), 0);
            check_int64("n=0 batch", p1_rs_batch(t0, NULL, NULL, 0, NULL), 0);
            p1_rs_free(t0);
        }
        int one[1] = {-123456789};
        p1_rs_table *t1 = p1_rs_build(one, 1);
        check_int64("n=1 total", p1_rs_query(t1, 0, 1), -123456789);
        check_int64("n=1 empty", p1_rs_query(t1, 0, 0), 0);
        p1_rs_free(t1);
        check_int64("NULL table query", p1_rs_query(NULL, 0, 1), 0);
        check_int64("NULL table batch", p1_rs_batch(NULL, NULL, NULL, 1, NULL), 0);
        p1_rs_free(NULL); /* 必须安全 */
    }

    /* 3) 全区间枚举：小向量 × 多种分布。 */
    enum { SMALL = 40 };
    int *a = (int *)malloc(SMALL * sizeof(int));
    if (!a) { printf("OOM\n"); return 2; }
    for (int pat = 0; pat < 6; pat++) {
        rng_state = 0x9e3779b9u + pat * 1000u;
        for (size_t i = 0; i < SMALL; i++) {
            switch (pat) {
                case 0: a[i] = (int)((i * 37) % 1000); break;        /* 仓库经典 */
                case 1: a[i] = (int)((i * 29) % 61) - 30; break;     /* 含负 */
                case 2: a[i] = (int)(xr() & 0x7fffffff); break;      /* 大正数 */
                case 3: a[i] = -(int)(xr() & 0x7fffffff); break;     /* 大负数 */
                case 4: a[i] = (xr() & 1u) ? 0x7fffffff : (int)0x80000000u; break; /* 极值 */
                default: a[i] = 7; break;                            /* 全相同 */
            }
        }
        char tag[32]; snprintf(tag, sizeof tag, "small-pat%d", pat);
        exhaust_compare(a, SMALL, tag);
    }
    free(a);

    /* 4) 随机 fuzz：中等规模多组随机区间，全部对拍顺序参考。 */
    for (int seed = 1; seed <= 20; seed++) {
        size_t n = 1 + (xr() % 3000);
        int *b = (int *)malloc(n * sizeof(int));
        if (!b) { printf("OOM\n"); return 2; }
        rng_state = (uint32_t)seed * 2654435761u;
        for (size_t i = 0; i < n; i++) b[i] = (int)(xr() ^ (xr() << 1));
        p1_rs_table *t = p1_rs_build(b, n);
        for (int q = 0; q < 3000; q++) {
            size_t l = xr() % (n + 1), r = xr() % (n + 1);
            if (l > r) { size_t tmp = l; l = r; r = tmp; }
            int64_t got = p1_rs_query(t, l, r);
            int64_t ref = p1_rs_ref_sum(b, l, r);
            check_int64("fuzz query", got, ref);
        }
        p1_rs_free(t);
        free(b);
    }

    /* 5) 大 n + 极值：前缀必然越过 int32，验证 int64 精确性与总量。 */
    {
        enum { BIG = 200000 };
        int *c = (int *)malloc(BIG * sizeof(int));
        if (!c) { printf("OOM\n"); return 2; }
        int64_t expect_total = 0;
        for (size_t i = 0; i < BIG; i++) {
            c[i] = (i & 1u) ? 0x7fffffff : (int)0x80000000u; /* ±2^31-? / -2^31 */
            expect_total += (int64_t)c[i];
        }
        p1_rs_table *t = p1_rs_build(c, BIG);
        check_int64("big alternating total", p1_rs_query(t, 0, BIG), expect_total);
        /* 随机长区间对拍 */
        rng_state = 0xdeadbeefu;
        for (int q = 0; q < 2000; q++) {
            size_t l = xr() % BIG, r = l + xr() % (BIG - l);
            check_int64("big interval", p1_rs_query(t, l, r),
                        p1_rs_ref_sum(c, l, r));
        }
        p1_rs_free(t);
        free(c);
    }

    printf("== test_rs: %d 项检查，fails=%d ==\n", checks, fails);
    return fails ? 1 : 0;
}
