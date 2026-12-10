/* p1_fast 正确性测试：p1_fast_sort（AF 原地基数）与 p1_radix_sort_fast
 * （外部 scratch 的 LSD 基数）的结果必须与 qsort 参考逐字节一致。
 *
 * 编译由 Makefile 完成：build/<mode>/test_fast。
 * 退出码 0 = 全部通过；非 0 = 有失败。 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <limits.h>
#include "p1_fast.h"

static int g_fails = 0;

static int cmp_int(const void *a, const void *b) {
    int x = *(const int *)a, y = *(const int *)b;
    return (x > y) - (x < y);
}

/* 确定性 xorshift，保证每次跑的输入一致、可复现 */
static uint32_t g_seed = 0x12345678u;
static uint32_t xr(void) {
    uint32_t x = g_seed;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    g_seed = x;
    return x;
}

static void check_one(const char *what, const int *base, size_t n) {
    int *ref = (int *)malloc(n * sizeof(int));
    int *work = (int *)malloc(n * sizeof(int));
    int *scratch = (int *)malloc((n ? n : 1) * sizeof(int));
    if (!ref || !work || !scratch) { fprintf(stderr, "OOM\n"); exit(2); }
    memcpy(ref, base, n * sizeof(int));
    qsort(ref, n, sizeof(int), cmp_int);

    memcpy(work, base, n * sizeof(int));
    p1_fast_sort(work, n);
    if (memcmp(work, ref, n * sizeof(int)) != 0 || !p1_fast_is_sorted(work, n)) {
        printf("FAIL p1_fast_sort %s n=%zu\n", what, n);
        for (size_t i = 0; i < n && i < 40; i++)
            printf("  [%zu] got=%d ref=%d\n", i, work[i], ref[i]);
        g_fails++;
    }

    memcpy(work, base, n * sizeof(int));
    p1_radix_sort_fast(work, n, scratch);
    if (memcmp(work, ref, n * sizeof(int)) != 0 || !p1_fast_is_sorted(work, n)) {
        printf("FAIL p1_radix_sort_fast %s n=%zu\n", what, n);
        g_fails++;
    }

    /* scratch=NULL 时应退化为 p1_fast_sort，仍须正确 */
    memcpy(work, base, n * sizeof(int));
    p1_radix_sort_fast(work, n, NULL);
    if (memcmp(work, ref, n * sizeof(int)) != 0) {
        printf("FAIL p1_radix_sort_fast(NULL scratch) %s n=%zu\n", what, n);
        g_fails++;
    }

    free(ref); free(work); free(scratch);
}

int main(void) {
    setbuf(stdout, NULL);

    /* 1) 固定边界向量：负数、0、INT_MIN/INT_MAX、重复、各种有序形态 */
    int vectors[][64] = {
        {0},
        {1, -1},
        {-1, 1},
        {INT_MIN, 0, INT_MAX},
        {INT_MAX, INT_MIN, 0, -1, 1},
        {3, 1, 2, 3, 1, 2, 3, 1},
        {-5, -1, -3, -100, 0, 2, 2, 7},
        {1, 2, 3, 4, 5, 6, 7, 8},
        {8, 7, 6, 5, 4, 3, 2, 1},
        {42, 42, 42, 42, 42},
        {INT_MIN, INT_MIN, INT_MAX, INT_MAX, 0, 0, -1, 1},
        {-2147483648, -2147483647, -1, 0, 1, 2147483646, 2147483647},
    };
    size_t lens[] = {1, 2, 2, 3, 5, 8, 8, 8, 8, 5, 8, 7};
    for (size_t v = 0; v < sizeof(lens) / sizeof(lens[0]); v++)
        check_one("fixed", vectors[v], lens[v]);

    /* 2) 小规模全排列级别的随机轰炸：覆盖分区/递归的各种桶形态 */
    size_t small_ns[] = {0, 1, 2, 3, 4, 5, 7, 8, 15, 16, 17, 31, 32, 33, 63, 64, 65, 100, 255, 256, 257, 500};
    for (unsigned it = 0; it < 4000; it++) {
        size_t n = small_ns[xr() % (sizeof(small_ns) / sizeof(small_ns[0]))];
        unsigned mode = xr() % 7;
        int *a = (int *)malloc((n ? n : 1) * sizeof(int));
        for (size_t i = 0; i < n; i++) {
            switch (mode) {
            case 0: a[i] = (int)(xr() ^ (xr() << 16)); break;                 /* 全 32 位有符号 */
            case 1: a[i] = (int)(xr() % 2001) - 1000; break;                    /* 窄范围含负 */
            case 2: a[i] = (int)(xr() % 7) - 3; break;                          /* 极小范围多重复 */
            case 3: a[i] = (int)i; break;                                      /* 已升序 */
            case 4: a[i] = (int)(n - i); break;                                /* 逆序 */
            case 5: a[i] = (xr() & 1u) ? INT_MIN : INT_MAX; break;             /* 两极 */
            default: a[i] = (xr() % 4) * (int)(xr() & 1 ? 1 : -1); break;      /* 少量值正负重复 */
            }
        }
        char tag[32]; snprintf(tag, sizeof tag, "stress#%u mode=%u", it, mode);
        check_one(tag, a, n);
        free(a);
    }

    /* 3) 验收规模：8000 与 600000 各若干种子，含半数负数 */
    size_t big_ns[] = {8000, 600000};
    for (size_t bi = 0; bi < sizeof(big_ns) / sizeof(big_ns[0]); bi++) {
        size_t n = big_ns[bi];
        for (unsigned seed = 1; seed <= 3; seed++) {
            g_seed = 0xABCDEF00u ^ (seed * 2654435761u);
            int *a = (int *)malloc(n * sizeof(int));
            for (size_t i = 0; i < n; i++)
                a[i] = (int)(xr() % 2000001u) - 1000000; /* 约一半为负 */
            char tag[32]; snprintf(tag, sizeof tag, "big seed=%u", seed);
            check_one(tag, a, n);
            free(a);
            printf("  big case n=%zu seed=%u ok\n", n, seed);
        }
    }

    if (g_fails == 0) {
        printf("test_fast: ALL PASS（固定向量 + 4000 组随机轰炸 + 8000/600000 规模对照 qsort）\n");
        return 0;
    }
    printf("test_fast: %d 组失败\n", g_fails);
    return 1;
}
