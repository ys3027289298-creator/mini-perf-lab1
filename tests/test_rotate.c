/* -*- coding: utf-8 -*-
 * test_rotate.c —— 旋转快速内核的正确性与边界自检。
 *
 * 对拍基准：与 src/perf1.c 的 p1_left_rotate（逐位搬移，k 遍单步）
 * 以及直接公式 expected[i] = src[(i+k) % n] 三方比对；
 * 覆盖 k=0、k=n（整圈）、k>n、n=0/1 等验收边界。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "rotate_fast.h"
#include "perf1.h"

static int fails = 0;

static void check(int cond, const char *msg) {
    if (!cond) { printf("  FAIL: %s\n", msg); fails++; }
}

/* 纯 C 逐位搬移参考：与 p1_left_rotate 同算法，但作用于独立副本，
 * 便于在同一份源数据上反复构造期望。 */
static void naive_left(const int *src, int *dst, size_t n, size_t k) {
    memcpy(dst, src, n * sizeof(int));
    if (n == 0) return;
    k %= n;
    for (size_t r = 0; r < k; r++) {
        int t = dst[0];
        for (size_t i = 1; i < n; i++) dst[i - 1] = dst[i];
        dst[n - 1] = t;
    }
}

static void formula_left(const int *src, int *dst, size_t n, size_t k) {
    if (n == 0) return;
    k %= n;
    for (size_t i = 0; i < n; i++) dst[i] = src[(i + k) % n];
}

typedef size_t (*left_fn)(int *, size_t, size_t);

static void run_left_suite(const char *name, left_fn fn) {
    printf("[left] %s\n", name);
    /* 穷举 n=0..40，k=0..2n+3（含整圈与超圈），多组数据模式 */
    for (size_t n = 0; n <= 40; n++) {
        int *base = (int *)malloc((n ? n : 1) * sizeof(int));
        int *work = (int *)malloc((n ? n : 1) * sizeof(int));
        int *ref_naive = (int *)malloc((n ? n : 1) * sizeof(int));
        int *ref_formula = (int *)malloc((n ? n : 1) * sizeof(int));
        for (size_t pat = 0; pat < 4; pat++) {
            for (size_t i = 0; i < n; i++) {
                switch (pat) {
                    case 0: base[i] = (int)((i * 37u) % 1000u) - 500; break;
                    case 1: base[i] = (int)i; break;
                    case 2: base[i] = (i % 3 == 0) ? 7 : -9; break;
                    default: base[i] = (int)(i * i) % 100000; break;
                }
            }
            for (size_t k = 0; k <= 2 * n + 3; k++) {
                memcpy(work, base, n * sizeof(int));
                size_t ret = fn(work, n, k);
                size_t kn = n ? (k % n) : 0;
                check(ret == kn, "返回值应为规范化 k");
                naive_left(base, ref_naive, n, k);
                formula_left(base, ref_formula, n, k);
                if (n > 0) {
                    check(memcmp(work, ref_naive, n * sizeof(int)) == 0,
                          "与逐位搬移结果不一致");
                    check(memcmp(work, ref_formula, n * sizeof(int)) == 0,
                          "与公式结果不一致");
                }
                /* 边界语义：k 规范化为 0 时（零位 / 整圈 / 倍数圈）原封不动 */
                if (kn == 0 && n > 0) {
                    check(memcmp(work, base, n * sizeof(int)) == 0,
                          "k%n==0 时必须不改变任何位置");
                }
            }
        }
        free(base); free(work); free(ref_naive); free(ref_formula);
    }
}

static void test_copy_and_right(void) {
    printf("[copy/right]\n");
    for (size_t n = 1; n <= 64; n++) {
        int *base = (int *)malloc(n * sizeof(int));
        int *out = (int *)malloc(n * sizeof(int));
        int *ref = (int *)malloc(n * sizeof(int));
        int *work = (int *)malloc(n * sizeof(int));
        for (size_t i = 0; i < n; i++) base[i] = (int)((i * 53u + 11u) % 997u);
        for (size_t k = 0; k <= 2 * n; k++) {
            size_t r = rot_left_copy(base, out, n, k);
            size_t kn = k % n;
            check(r == kn, "copy 返回规范化 k");
            formula_left(base, ref, n, k);
            check(memcmp(out, ref, n * sizeof(int)) == 0, "rot_left_copy 结果错误");

            /* 右转与“左移 n-k”一致，并与 p1_right_rotate 对拍 */
            memcpy(work, base, n * sizeof(int));
            rot_right_fast(work, n, k);
            if (kn == 0) memcpy(ref, base, n * sizeof(int));
            else formula_left(base, ref, n, n - kn);
            check(memcmp(work, ref, n * sizeof(int)) == 0, "rot_right_fast 结果错误");

            memcpy(work, base, n * sizeof(int));
            p1_right_rotate(work, n, k);
            check(memcmp(work, ref, n * sizeof(int)) == 0, "右转与 p1_right_rotate 不一致");
        }
        free(base); free(out); free(ref); free(work);
    }
}

static void test_full_circle_at_100k(void) {
    /* 验收第 11 条：十万条量级，转整圈必须回到原样（且三种内核都要）。 */
    enum { N = 100000 };
    int *a = (int *)malloc(N * sizeof(int));
    int *b = (int *)malloc(N * sizeof(int));
    if (!a || !b) { printf("  SKIP: 分配失败\n"); return; }
    for (size_t i = 0; i < N; i++) a[i] = (int)((i * 37u) % 100000u);
    struct { const char *name; left_fn fn; } fs[] = {
        {"reverse", rot_left_reverse}, {"cycle", rot_left_cycle}, {"fast", rot_left_fast},
    };
    for (size_t f = 0; f < sizeof(fs) / sizeof(fs[0]); f++) {
        memcpy(b, a, N * sizeof(int));
        size_t r = fs[f].fn(b, N, N);          /* 整圈 */
        check(r == 0, "整圈返回 0");
        check(memcmp(b, a, N * sizeof(int)) == 0, "100k 整圈未回到原样");
        memcpy(b, a, N * sizeof(int));
        fs[f].fn(b, N, 3 * N + 7);             /* 三整圈再加 7 位 */
        int expect0 = a[7];
        check(b[0] == expect0 && b[N - 1] == a[(N + 7 - 1) % N],
              "100k 超圈移位结果错误");
    }
    free(a); free(b);
}

static void test_null_and_zero(void) {
    printf("[null/zero]\n");
    check(rot_left_fast(NULL, 0, 5) == 0, "n=0 应返回 0");
    check(rot_left_fast(NULL, 10, 3) == 3, "NULL 指针安全返回规范化值");
    int x[1] = {42};
    check(rot_left_fast(x, 1, 5) == 0 && x[0] == 42, "n=1 任意 k 不动");
    check(rot_left_reverse(x, 1, 0) == 0 && x[0] == 42, "n=1 k=0 不动");
    int y[3] = {1, 2, 3};
    check(rot_left_cycle(y, 3, 0) == 0 && y[0] == 1 && y[2] == 3, "k=0 不动");
    check(strcmp(rot_engine_name(), "rotate-cycle-gcd-v1") == 0, "引擎标识");
}

int main(void) {
    setbuf(stdout, NULL);
    test_null_and_zero();
    run_left_suite("rot_left_reverse（三次反转）", rot_left_reverse);
    run_left_suite("rot_left_cycle（gcd 环移）", rot_left_cycle);
    run_left_suite("rot_left_fast（默认环移）", rot_left_fast);
    test_copy_and_right();
    test_full_circle_at_100k();
    printf("test_rotate fails=%d\n", fails);
    return fails ? 1 : 0;
}
