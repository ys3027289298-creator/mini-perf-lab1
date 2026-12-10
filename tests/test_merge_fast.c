/* 两段归并的正确性与规模行为核查。
 *
 * 覆盖：
 *   - 与逐元素插入版（p1_merge_pair_naive，即旧 p1_merge_sorted 的算法）逐元素一致
 *   - 两段长度相差悬殊、完全不相交、全相等、全重复、已首尾相接
 *   - 空段与两段都空
 *   - 原 p1_merge_sorted 已改为走快实现，结果同样对齐
 *   - 分段切块（内部按名次切 4 段）在各尺寸下都不改变结果
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "perf1.h"
#include "p1_merge_fast.h"

static int fails = 0;

static unsigned long long rng_state = 0x9e3779b97f4a7c15ULL;

static unsigned rnd(void) {
    rng_state ^= rng_state << 13;
    rng_state ^= rng_state >> 7;
    rng_state ^= rng_state << 17;
    return (unsigned)(rng_state >> 16);
}

static int cmp_int(const void *x, const void *y) {
    int a = *(const int *)x, b = *(const int *)y;
    return (a > b) - (a < b);
}

static void fill_sorted(int *a, size_t n, int spread) {
    for (size_t i = 0; i < n; i++) a[i] = (int)(rnd() % (unsigned)spread) - spread / 2;
    qsort(a, n, sizeof(int), cmp_int);
}

/* 用旧算法当参照：它本身就是"逐元素归并"的定义。 */
static void check_against_naive(const int *a, size_t na, const int *b, size_t nb,
                                const char *label) {
    size_t n = na + nb;
    int *got = (int *)malloc((n ? n : 1) * sizeof(int));
    int *ref = (int *)malloc((n ? n : 1) * sizeof(int));
    if (!got || !ref) { printf("%s: 分配失败\n", label); fails++; free(got); free(ref); return; }
    size_t g = p1_merge_pair(a, na, b, nb, got);
    size_t r = p1_merge_pair_naive(a, na, b, nb, ref);
    if (g != n || r != n) {
        printf("%s: 返回长度 %zu/%zu，期望 %zu\n", label, g, r, n);
        fails++;
    } else if (memcmp(got, ref, n * sizeof(int)) != 0) {
        for (size_t i = 0; i < n; i++) {
            if (got[i] != ref[i]) {
                printf("%s: 第 %zu 个元素 %d != %d\n", label, i, got[i], ref[i]);
                break;
            }
        }
        fails++;
    }
    free(got);
    free(ref);
}

static void check_sorted_result(const int *a, size_t na, const int *b, size_t nb,
                                const char *label) {
    size_t n = na + nb;
    int *got = (int *)malloc((n ? n : 1) * sizeof(int));
    if (!got) return;
    p1_merge_pair(a, na, b, nb, got);
    int ok = 1;
    for (size_t i = 1; i < n; i++) if (got[i - 1] > got[i]) ok = 0;
    if (!ok) { printf("%s: 结果不是升序\n", label); fails++; }
    free(got);
}

int main(void) {
    setbuf(stdout, NULL);
    const size_t sizes[] = {0, 1, 2, 3, 7, 8, 9, 16, 33, 100, 511, 512, 513,
                            1000, 1023, 1024, 1025, 2000, 4000, 20000, 200000};
    size_t ns = sizeof(sizes) / sizeof(sizes[0]);
    size_t maxn = 200000;
    int *a = (int *)malloc(maxn * sizeof(int));
    int *b = (int *)malloc(maxn * sizeof(int));
    if (!a || !b) return 1;

    /* 同长度随机、含重复、已排序 */
    for (size_t s = 0; s < ns; s++) {
        size_t n = sizes[s];
        fill_sorted(a, n, 1000000);
        fill_sorted(b, n, 1000000);
        check_against_naive(a, n, b, n, "等长随机");
        check_sorted_result(a, n, b, n, "等长随机");
    }

    /* 大量重复值：稳定口径下结果仍与逐元素归并完全一致 */
    for (size_t s = 0; s < ns; s++) {
        size_t n = sizes[s];
        fill_sorted(a, n, 5);
        fill_sorted(b, n, 5);
        check_against_naive(a, n, b, n, "大量重复");
    }

    /* 长度悬殊 */
    for (size_t s = 0; s < ns; s++) {
        size_t n = sizes[s];
        size_t m = n / 7;
        fill_sorted(a, n, 1000000);
        fill_sorted(b, m, 1000000);
        check_against_naive(a, n, b, m, "a 长 b 短");
        fill_sorted(a, m, 1000000);
        fill_sorted(b, n, 1000000);
        check_against_naive(a, m, b, n, "a 短 b 长");
    }

    /* 两段完全不相交（首尾相接、整体倒挂）、全相等 */
    {
        size_t n = 1000;
        for (size_t i = 0; i < n; i++) { a[i] = (int)i; b[i] = (int)(n + i); }
        check_against_naive(a, n, b, n, "a 全部小于 b");
        check_against_naive(b, n, a, n, "b 全部小于 a");
        for (size_t i = 0; i < n; i++) { a[i] = 7; b[i] = 7; }
        check_against_naive(a, n, b, n, "全相等");
    }

    /* 空段与两段都空 */
    {
        int out[4] = {-1, -1, -1, -1};
        if (p1_merge_pair(NULL, 0, NULL, 0, NULL) != 0) { printf("两段都空返回非 0\n"); fails++; }
        int x[3] = {1, 2, 3};
        if (p1_merge_pair(NULL, 0, x, 3, out) != 3 || memcmp(out, x, sizeof x)) {
            printf("a 空时结果不对\n"); fails++;
        }
        if (p1_merge_pair(x, 3, NULL, 0, out) != 3 || memcmp(out, x, sizeof x)) {
            printf("b 空时结果不对\n"); fails++;
        }
    }

    /* 原 p1_merge_sorted 现在也走快实现，抽查对齐 */
    {
        size_t n = 4000;
        fill_sorted(a, n, 1000000);
        fill_sorted(b, n, 1000000);
        int *got = (int *)malloc(2 * n * sizeof(int));
        int *ref = (int *)malloc(2 * n * sizeof(int));
        size_t g = p1_merge_sorted(a, n, b, n, got);
        size_t r = p1_merge_pair_naive(a, n, b, n, ref);
        if (g != r || memcmp(got, ref, 2 * n * sizeof(int)) != 0) {
            printf("p1_merge_sorted 与逐元素归并不一致\n"); fails++;
        }
        free(got); free(ref);
    }

    printf("merge fast check fails=%d\n", fails);
    free(a); free(b);
    return fails ? 1 : 0;
}
