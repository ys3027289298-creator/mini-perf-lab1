/*
 * test_sort_fast.c —— p1_fast_sort / p1_radix_sort(现行快路径) 对拍
 *
 * 用法：./build/plain/test_sort_fast   （make test 会自动跑）
 * 退出码非零表示有不一致。规模以小/中量为主，覆盖 cutoff 边界与
 * 各种重复形态；27M/54M 的全规模逐字节对拍在 bench/sort_fast_bench.c。
 * MODE=asan 下同样应干净退出。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include "perf1.h"
#include "sort_fast.h"

static unsigned g_seed = 0x9e3779b9u;
static unsigned xr(void) {
    unsigned x = g_seed;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    g_seed = x;
    return g_seed;
}

static int cmp_int(const void *x, const void *y) {
    int a = *(const int *)x, b = *(const int *)y;
    return (a > b) - (a < b);
}

static size_t g_cases = 0;
static int g_fails = 0;

static void check_one(const int *base, size_t n, const char *label) {
    g_cases++;
    int *ref = malloc(n ? n * sizeof(int) : 1);
    int *work1 = malloc(n ? n * sizeof(int) : 1);
    int *work2 = malloc(n ? n * sizeof(int) : 1);
    if (!ref || !work1 || !work2) { printf("oom at %s n=%zu\n", label, n); exit(2); }

    if (n) memcpy(ref, base, n * sizeof(int));
    qsort(ref, n, sizeof(int), cmp_int);

    if (n) memcpy(work1, base, n * sizeof(int));
    p1_fast_sort(work1, n);
    if (n && memcmp(work1, ref, n * sizeof(int)) != 0) {
        printf("FAIL p1_fast_sort %s n=%zu\n", label, n);
        for (size_t i = 0; i < n && i < 16; i++)
            printf("  [%zu] got=%d ref=%d\n", i, work1[i], ref[i]);
        g_fails++;
    }

    if (n) memcpy(work2, base, n * sizeof(int));
    p1_radix_sort(work2, n); /* 现在应转调同一个快内核 */
    if (n && memcmp(work2, ref, n * sizeof(int)) != 0) {
        printf("FAIL p1_radix_sort(dispatch) %s n=%zu\n", label, n);
        g_fails++;
    }

    /* 升序与相邻关系再独立查一遍（memcmp 之外的第二道） */
    for (size_t i = 1; i < n; i++) {
        if (work1[i - 1] > work1[i]) {
            printf("FAIL not ascending %s n=%zu at %zu\n", label, n, i);
            g_fails++; break;
        }
    }

    free(ref); free(work1); free(work2);
}

static void fill_pattern(int *a, size_t n, int pattern) {
    switch (pattern) {
    case 0: /* 全范围随机 */
        for (size_t i = 0; i < n; i++) a[i] = (int)(xr() ^ (xr() << 1));
        break;
    case 1: /* 窄范围、大量重复 */
        for (size_t i = 0; i < n; i++) a[i] = (int)(xr() % 7) - 3;
        break;
    case 2: /* 九成同一个值 */
        for (size_t i = 0; i < n; i++) a[i] = (xr() % 100 < 90) ? 42 : (int)(xr() % 201) - 100;
        break;
    case 3: /* 已有序 */
        for (size_t i = 0; i < n; i++) a[i] = (int)i - 1000;
        break;
    case 4: /* 逆序 */
        for (size_t i = 0; i < n; i++) a[i] = (int)(n - i) - 1000;
        break;
    case 5: /* 只有两个极值 */
        for (size_t i = 0; i < n; i++) a[i] = (xr() & 1) ? INT32_MIN : INT32_MAX;
        break;
    case 6: /* 少量离散值 */
        for (size_t i = 0; i < n; i++) a[i] = (int[]){-100, -1, 0, 1, 2, 7, 42, 1000}[xr() % 8];
        break;
    default: /* 随机有符号小范围 */
        for (size_t i = 0; i < n; i++) a[i] = (int)(xr() % 100001u) - 50000;
        break;
    }
}

int main(void) {
    setbuf(stdout, NULL);

    /* 固定边界用例 */
    int e0[1] = {0};
    int e1[1] = {7};
    int e2[2] = {2, 1};
    int e3[5] = {1, 2, 3, 4, 5};
    int e4[5] = {5, 4, 3, 2, 1};
    int e5[6] = {9, 9, 9, 9, 9, 9};
    int e6[8] = {INT32_MIN, -1, 0, 1, INT32_MAX, INT32_MIN, INT32_MAX, 0};
    int e7[49] = {0};
    int e8[48] = {0};
    for (int i = 0; i < 49; i++) e7[i] = (49 - i) * 3 - 7;
    for (int i = 0; i < 48; i++) e8[i] = (i & 1) ? (int)(xr() % 5) : -((int)(xr() % 5));
    check_one(e0, 0, "empty-array");
    check_one(e1, 1, "single");
    check_one(e2, 2, "two-rev");
    check_one(e3, 5, "sorted");
    check_one(e4, 5, "reverse");
    check_one(e5, 6, "equal");
    check_one(e6, 8, "extremes");
    check_one(e8, 48, "cutoff-48");
    check_one(e7, 49, "cutoff-49");

    /* 随机对拍：覆盖 cutoff 上下与各种形态、种子 */
    size_t sizes[] = {2, 3, 7, 16, 31, 47, 48, 49, 63, 64, 65, 100, 255, 256, 257,
                      1000, 4096, 20000};
    for (unsigned seed = 1; seed <= 24; seed++) {
        g_seed = seed * 2654435761u + 12345u;
        for (size_t si = 0; si < sizeof(sizes) / sizeof(sizes[0]); si++) {
            size_t n = sizes[si];
            int *a = malloc(n * sizeof(int));
            if (!a) { printf("oom\n"); return 2; }
            for (int pat = 0; pat < 8; pat++) {
                fill_pattern(a, n, pat);
                char label[64];
                snprintf(label, sizeof label, "seed=%u n=%zu pat=%d", seed, n, pat);
                check_one(a, n, label);
            }
            free(a);
        }
    }

    /* 两个中等规模的完整对拍（基数多层递归 + qsort 参考） */
    for (int big = 0; big < 4; big++) {
        size_t n = 123457u + (size_t)big * 7919u;
        int *a = malloc(n * sizeof(int));
        if (!a) { printf("oom\n"); return 2; }
        g_seed = 0xABCDEF00u + (unsigned)big;
        fill_pattern(a, n, big % 2 ? 0 : 2);
        char label[64]; snprintf(label, sizeof label, "medium-%d", big);
        check_one(a, n, label);
        free(a);
    }

    printf("test_sort_fast: cases=%zu fails=%d cutoff=%d\n",
           g_cases, g_fails, p1_fast_cutoff());
    return g_fails ? 1 : 0;
}
