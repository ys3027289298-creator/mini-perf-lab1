#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include "perf1_sort_fast.h"

static int cmp_int(const void *x, const void *y) {
    int u = *(const int *)x, v = *(const int *)y;
    return (u > v) - (u < v);
}

static unsigned rng_state;
static int rnd(void) {
    rng_state = rng_state * 1103515245u + 12345u;
    return (int)((rng_state >> 8) & 0x7fffffff) - 0x3fffffff;
}

static int fails = 0;

/* 全分布正确性：随机/窄范围/结构化/全等/双值/逆序，对照 qsort。 */
static void check_dist(size_t n, int mode, const char *tag) {
    int *a = malloc((n ? n : 1) * sizeof(int));
    int *ref = malloc((n ? n : 1) * sizeof(int));
    rng_state = 20261211;
    for (size_t i = 0; i < n; i++) {
        int v;
        switch (mode) {
            case 1: v = rnd() % 1000; break;              /* 窄范围多重复 */
            case 2: v = (int)((i * 7) % 100000); break;   /* 结构化 */
            case 3: v = 7; break;                         /* 全等 */
            case 4: v = (i & 1) ? INT32_MAX : INT32_MIN;  /* 双值 */ break;
            case 5: v = (int)(n - i); break;              /* 逆序 */
            default: v = rnd();                           /* 宽范围随机 */
        }
        a[i] = v;
        ref[i] = v;
    }
    qsort(ref, n, sizeof(int), cmp_int);

    /* 自管理入口 */
    p1_sort_fast(a, n);
    if (memcmp(a, ref, n * sizeof(int)) != 0) {
        printf("[FAIL] %s n=%zu mode=%d: 与 qsort 升序不一致\n", tag, n, mode);
        fails++;
    }
    /* 需求 1：输出严格非降序 */
    if (!p1_sort_fast_is_sorted(a, n)) {
        printf("[FAIL] %s n=%zu mode=%d: 输出不是升序\n", tag, n, mode);
        fails++;
    }

    /* 注入缓冲入口，结果必须相同 */
    rng_state = 20261211;
    for (size_t i = 0; i < n; i++) {
        int v;
        switch (mode) {
            case 1: v = rnd() % 1000; break;
            case 2: v = (int)((i * 7) % 100000); break;
            case 3: v = 7; break;
            case 4: v = (i & 1) ? INT32_MAX : INT32_MIN; break;
            case 5: v = (int)(n - i); break;
            default: v = rnd();
        }
        a[i] = v;
    }
    size_t cap = n < SORT_FAST_SCRATCH_CAP ? n : SORT_FAST_SCRATCH_CAP;
    int *scratch = malloc((cap ? cap : 1) * sizeof(int));
    p1_sort_fast_with(a, n, scratch, cap);
    if (memcmp(a, ref, n * sizeof(int)) != 0) {
        printf("[FAIL] %s n=%zu mode=%d: 注入缓冲入口结果不一致\n", tag, n, mode);
        fails++;
    }
    free(scratch);
    free(a);
    free(ref);
}

/* 需求 2：已升序输入，输出与原输入逐个相等（恒等）。 */
static void check_sorted_identity(size_t n) {
    int *a = malloc((n ? n : 1) * sizeof(int));
    int *orig = malloc((n ? n : 1) * sizeof(int));
    rng_state = 99;
    for (size_t i = 0; i < n; i++) a[i] = rnd();
    qsort(a, n, sizeof(int), cmp_int);
    memcpy(orig, a, n * sizeof(int));
    p1_sort_fast(a, n);
    if (memcmp(a, orig, n * sizeof(int)) != 0) {
        printf("[FAIL] sorted-identity n=%zu: 有序输入输出未与原输入逐个相等\n", n);
        fails++;
    }
    free(a);
    free(orig);
}

/* 边界：空、单元素、两个元素、INT_MIN/INT_MAX 混合。 */
static void check_edges(void) {
    int dummy[1] = {0};
    p1_sort_fast(dummy, 0);
    p1_sort_fast(dummy, 1);
    int two[2] = {INT32_MAX, INT32_MIN};
    p1_sort_fast(two, 2);
    if (two[0] != INT32_MIN || two[1] != INT32_MAX) {
        printf("[FAIL] 两元素边界排序错误\n");
        fails++;
    }
    int edge[8] = {INT32_MIN, INT32_MAX, 0, -1, INT32_MIN, INT32_MAX, 1, -0};
    int want[8];
    memcpy(want, edge, sizeof edge);
    qsort(want, 8, sizeof(int), cmp_int);
    p1_sort_fast(edge, 8);
    if (memcmp(edge, want, sizeof edge) != 0) {
        printf("[FAIL] INT_MIN/INT_MAX 混合排序错误\n");
        fails++;
    }
}

int main(void) {
    setbuf(stdout, NULL);

    check_edges();

    size_t sizes[] = {0, 1, 2, 3, 7, 15, 16, 17, 31, 32, 33, 100,
                      1500, 3000, 79999, 80000, 80001, 120000, 160000,
                      200000, 500000};
    for (size_t s = 0; s < sizeof(sizes) / sizeof(sizes[0]); s++)
        for (int mode = 0; mode < 6; mode++)
            check_dist(sizes[s], mode, "dist");

    for (size_t n = 0; n <= 600; n++)
        for (int mode = 0; mode < 6; mode++)
            check_dist(n, mode, "small");

    size_t id_sizes[] = {2, 100, 1500, 3000, 160000};
    for (size_t s = 0; s < sizeof(id_sizes) / sizeof(id_sizes[0]); s++)
        check_sorted_identity(id_sizes[s]);

    if (fails == 0) printf("test_sort_fast: ALL PASS\n");
    return fails ? 1 : 0;
}
