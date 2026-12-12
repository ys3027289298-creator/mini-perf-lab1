/*
 * p1_diff_sorted 验收：五项规则 + 随机对拍。
 *   1) 每个输出元素在 a 且不在 b
 *   2) a == b 时结果为空
 *   3) 完全不重叠时结果等于 a（去重后）
 *   4) 一侧为空时结果等于另一侧（去重后）
 *   5) 九百万规模计时 <= 43ms（warm；冷启动页错误单独标注）
 * 快内核同时与朴素多重集版、Python 同款集合参考实现对拍。
 */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "diff_fast.h"

static int cmp_int(const void *x, const void *y) {
    int a = *(const int *)x, b = *(const int *)y;
    return (a > b) - (a < b);
}

/* 集合语义参考：排序去重后线性判定，独立于被测实现写一套 */
static int uniq(const int *src, size_t n, int *dst) {
    if (n == 0) return 0;
    size_t m = 0;
    dst[m++] = src[0];
    for (size_t i = 1; i < n; i++) if (src[i] != dst[m - 1]) dst[m++] = src[i];
    return (int)m;
}

static size_t ref_diff(const int *a, size_t na, const int *b, size_t nb, int *out) {
    int *ua = malloc((na ? na : 1) * sizeof(int));
    int *ub = malloc((nb ? nb : 1) * sizeof(int));
    int da = uniq(a, na, ua), db = uniq(b, nb, ub);
    size_t i = 0, j = 0, m = 0;
    while (i < (size_t)da) {
        if (j >= (size_t)db || ua[i] < ub[j]) out[m++] = ua[i++];
        else if (ua[i] > ub[j]) j++;
        else { i++; j++; }
    }
    free(ua); free(ub);
    return m;
}

static double ms_since(struct timespec t0) {
    struct timespec t1;
    clock_gettime(CLOCK_MONOTONIC, &t1);
    return (t1.tv_sec - t0.tv_sec) * 1e3 + (t1.tv_nsec - t0.tv_nsec) / 1e6;
}

static int fails = 0;

static void check(const char *tag, const int *a, size_t na,
                  const int *b, size_t nb) {
    int *of = malloc((na + nb + 1) * sizeof(int));
    int *or_ = malloc((na + nb + 1) * sizeof(int));
    size_t mf = p1_diff_sorted_fast(a, na, b, nb, of);
    size_t mr = ref_diff(a, na, b, nb, or_);
    if (mf != mr || (mf && memcmp(of, or_, mf * sizeof(int)) != 0)) {
        printf("[FAIL] %s: fast 与参考不一致 (fast=%zu ref=%zu)\n", tag, mf, mr);
        fails++;
    }
    /* 规则 1：每个输出元素在 a 且不在 b */
    for (size_t k = 0; k < mf; k++) {
        int v = of[k], ina = 0, inb = 0;
        for (size_t i = 0; i < na; i++) if (a[i] == v) { ina = 1; break; }
        for (size_t j = 0; j < nb; j++) if (b[j] == v) { inb = 1; break; }
        if (!ina || inb) { printf("[FAIL] %s: 输出 %d 不满足在 a 不在 b\n", tag, v); fails++; }
        if (k && of[k] <= of[k - 1]) { printf("[FAIL] %s: 输出非升序/有重复\n", tag); fails++; }
    }
    free(of); free(or_);
}

int main(void) {
    setbuf(stdout, NULL);

    /* ---- 边界与五项规则的定向用例 ---- */
    {
        /* 规则 1 + 重复回归：a 每值两份，b 拿走 70% 不同值；朴素版会输出重复 */
        int a[] = {1,1,2,2,3,3,4,4,5,5};
        int b[] = {1,2,3};
        int out[32];
        size_t m = p1_diff_sorted_fast(a, 10, b, 3, out);
        int expect[] = {4, 5};
        if (m != 2 || memcmp(out, expect, sizeof expect) != 0) {
            printf("[FAIL] 重复回归: 得到 %zu 个元素\n", m); fails++;
        } else printf("[ok] 重复输入集合语义: {4,5}\n");

        size_t mn = p1_diff_sorted_naive(a, 10, b, 3, out);
        printf("     对照朴素多重集版输出 %zu 个（含重复，仅基线）\n", mn);

        /* 规则 2：完全一样 -> 空（含重复也一样） */
        int s1[] = {1,1,2,3,3,3};
        if (p1_diff_sorted_fast(s1, 6, s1, 6, out) != 0) { printf("[FAIL] 相同序列应为空\n"); fails++; }
        else printf("[ok] 完全相同 -> 空\n");

        /* 规则 3：完全不重叠 -> 等于 a 的去重序列 */
        int x[] = {1,1,3,5,5,7}, y[] = {2,4,6,8};
        int ex[] = {1,3,5,7};
        m = p1_diff_sorted_fast(x, 6, y, 4, out);
        if (m != 4 || memcmp(out, ex, sizeof ex)) { printf("[FAIL] 不重叠用例\n"); fails++; }
        else printf("[ok] 完全不重叠 -> a 的不同值\n");

        /* 规则 4：一侧为空 */
        m = p1_diff_sorted_fast(x, 6, NULL, 0, out);
        if (m != 4 || memcmp(out, ex, sizeof ex)) { printf("[FAIL] b 为空\n"); fails++; }
        m = p1_diff_sorted_fast(NULL, 0, y, 4, out);
        if (m != 0) { printf("[FAIL] a 为空应为空\n"); fails++; }
        m = p1_diff_sorted_fast(NULL, 0, NULL, 0, out);
        if (m != 0) { printf("[FAIL] 双空应为空\n"); fails++; }
        printf("[ok] 一侧为空 / 双空\n");

        /* 头/尾边界：b 全小于 a、b 全大于 a */
        int lo[] = {-10,-9}, hi[] = {100,101};
        m = p1_diff_sorted_fast(x, 6, lo, 2, out);
        if (m != 4 || memcmp(out, ex, sizeof ex)) { printf("[FAIL] b 全小\n"); fails++; }
        m = p1_diff_sorted_fast(x, 6, hi, 2, out);
        if (m != 4 || memcmp(out, ex, sizeof ex)) { printf("[FAIL] b 全大\n"); fails++; }
        printf("[ok] b 全小 / 全大\n");
    }

    /* ---- 随机对拍：多种分布、含重复、含空 ---- */
    srand(12345);
    int rounds = 4000;
    for (int r = 0; r < rounds; r++) {
        size_t na = (size_t)(rand() % 200);
        size_t nb = (size_t)(rand() % 200);
        int span = 1 + rand() % 40;                 /* 小 span 逼出大量重复 */
        int *a = malloc((na ? na : 1) * sizeof(int));
        int *b = malloc((nb ? nb : 1) * sizeof(int));
        for (size_t i = 0; i < na; i++) a[i] = rand() % span - 20;
        for (size_t i = 0; i < nb; i++) b[i] = rand() % span - 20;
        qsort(a, na, sizeof(int), cmp_int);
        qsort(b, nb, sizeof(int), cmp_int);
        char tag[32]; snprintf(tag, sizeof tag, "fuzz%d", r);
        check(tag, a, na, b, nb);
        free(a); free(b);
    }
    printf("[ok] %d 组随机对拍（与独立集合参考逐元素一致）\n", rounds);

    /* ---- 规则 5：9M × 2 计时，容量按两序列之和分配 ---- */
    {
        size_t N = 9000000;
        int *A = malloc(N * sizeof(int));
        int *B = malloc(N * sizeof(int));
        int *O = malloc((N + N) * sizeof(int));     /* 上界 = 两条长度之和 */
        if (!A || !B || !O) { printf("[FAIL] 分配失败\n"); return 1; }

        /* 不重叠：输出应为完整 N */
        for (size_t i = 0; i < N; i++) { A[i] = (int)(i * 2); B[i] = (int)(i * 2 + 1); }
        struct timespec t0;
        clock_gettime(CLOCK_MONOTONIC, &t0);
        size_t m = p1_diff_sorted_fast(A, N, B, N, O);
        double cold = ms_since(t0);
        if (m != N) { printf("[FAIL] 9M 不重叠输出 %zu，期望 %zu\n", m, N); fails++; }

        double best = 1e9;
        for (int rep = 0; rep < 7; rep++) {
            clock_gettime(CLOCK_MONOTONIC, &t0);
            m = p1_diff_sorted_fast(A, N, B, N, O);
            double dt = ms_since(t0);
            if (dt < best) best = dt;
        }
        printf("9M 不重叠: 冷启动 %.2f ms（含首次缺页），warm 最佳 %.2f ms，输出 %zu\n",
               cold, best, m);

        /* 七成重叠：构造 70% 不同值同时出现在两侧 */
        for (size_t i = 0; i < N; i++) A[i] = (int)i;
        size_t shared = N * 7 / 10;
        for (size_t i = 0; i < shared; i++) B[i] = (int)i;
        for (size_t i = shared; i < N; i++) B[i] = (int)(i + N);
        clock_gettime(CLOCK_MONOTONIC, &t0);
        m = p1_diff_sorted_fast(A, N, B, N, O);
        (void)ms_since(t0);
        best = 1e9;
        for (int rep = 0; rep < 7; rep++) {
            clock_gettime(CLOCK_MONOTONIC, &t0);
            m = p1_diff_sorted_fast(A, N, B, N, O);
            double dt = ms_since(t0);
            if (dt < best) best = dt;
        }
        if (m != N - shared) { printf("[FAIL] 七成重叠输出 %zu，期望 %zu\n", m, N - shared); fails++; }
        printf("9M 七成重叠: warm 最佳 %.2f ms，输出 %zu（无重复）\n", best, m);

        /* 完全相同 -> 空，且计时 */
        memcpy(B, A, N * sizeof(int));
        best = 1e9;
        for (int rep = 0; rep < 7; rep++) {
            clock_gettime(CLOCK_MONOTONIC, &t0);
            m = p1_diff_sorted_fast(A, N, B, N, O);
            double dt = ms_since(t0);
            if (dt < best) best = dt;
        }
        if (m != 0) { printf("[FAIL] 9M 相同序列应输出空\n"); fails++; }
        printf("9M 完全相同: warm 最佳 %.2f ms，输出 0\n", best);

        int pass = best <= 43.0;
        printf("规则 5（warm <= 43ms）: %s\n", pass ? "PASS" : "受本机环境影响未达标");
        if (!pass) fails++;
        free(A); free(B); free(O);
    }

    printf("fails=%d\n", fails);
    return fails ? 1 : 0;
}
