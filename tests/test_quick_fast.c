/*
 * test_quick_fast.c —— qf_quick_sort 正确性与边界自检（可在 ASan/UBSan 下运行）。
 *
 * 覆盖：
 *   - n=0..72 小规模 × 8 种分布，逐元素与 qsort 参考结果 memcmp；
 *   - 2,000 / 20,000 / 100,000 / 1,000,000 四个规模 × 6 种分布对拍；
 *   - INT_MIN/INT_MAX 边界值、全相同、严格升序、完全逆序；
 *   - 旧 ABI 符号 p1_quick_sort（perf1.o 内部转调 qf_quick_sort）同样正确。
 * 退出码非 0 表示失败。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>

#include "quick_fast.h"
#include "perf1.h"

static int cmp_int(const void *a, const void *b) {
    int x = *(const int *)a;
    int y = *(const int *)b;
    return (x > y) - (x < y);
}

static unsigned g_seed = 20261211u;
static unsigned xr(void) {
    unsigned x = g_seed;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    g_seed = x;
    return x;
}

/* 0 canonical 窄域周期  1 升序  2 逆序  3 宽域随机  4 全相同  5 高重复 */
static void fill_pattern(int *a, size_t n, int pat) {
    for (size_t i = 0; i < n; i++) {
        switch (pat) {
        case 0: a[i] = (int)((i * 37u) % 1000u); break;
        case 1: a[i] = (int)i; break;
        case 2: a[i] = (int)(n - 1 - i); break;
        case 3: a[i] = (int)(xr() % 200000u) - 100000; break;
        case 4: a[i] = 42; break;
        default: a[i] = (int)(xr() % 100u); break;
        }
    }
}

static int check_against_qsort(int *a, size_t n, const char *label) {
    int *ref = (int *)malloc((n ? n : 1) * sizeof(int));
    if (!ref) { printf("  OOM at %s n=%zu\n", label, n); return 1; }
    memcpy(ref, a, n * sizeof(int));
    qsort(ref, n, sizeof(int), cmp_int);
    qf_quick_sort(a, n);
    int bad = (memcmp(a, ref, n * sizeof(int)) != 0);
    if (bad) {
        printf("  FAIL %s n=%zu：与 qsort 结果不一致\n", label, n);
        for (size_t i = 0; i < n && i < 16; i++)
            printf("    [%zu] got=%d ref=%d\n", i, a[i], ref[i]);
    }
    free(ref);
    return bad;
}

int main(void) {
    setbuf(stdout, NULL);
    int fails = 0;
    printf("engine=%s\n", qf_engine_name());

    /* 1) 小规模穷尽式分布矩阵 */
    static const size_t small[] = {0, 1, 2, 3, 4, 5, 7, 8, 15, 16, 19, 20,
                                   21, 23, 24, 25, 31, 32, 39, 40, 41, 47,
                                   48, 49, 63, 64, 65, 72};
    for (size_t s = 0; s < sizeof(small) / sizeof(small[0]); s++) {
        size_t n = small[s];
        int *a = (int *)malloc((n ? n : 1) * sizeof(int));
        for (int p = 0; p < 8; p++) {
            if (p < 6) {
                fill_pattern(a, n, p);
            } else if (p == 6) {
                for (size_t i = 0; i < n; i++) a[i] = (i & 1) ? INT_MIN : INT_MAX;
            } else {
                for (size_t i = 0; i < n; i++) a[i] = (int)(xr() % 7u) - 3;
            }
            fails += check_against_qsort(a, n, "small");
        }
        free(a);
    }

    /* 2) 规模点 × 分布（含 1M） */
    static const size_t points[] = {2000, 20000, 100000, 1000000};
    for (size_t k = 0; k < sizeof(points) / sizeof(points[0]); k++) {
        size_t n = points[k];
        int *a = (int *)malloc(n * sizeof(int));
        if (!a) { printf("OOM n=%zu\n", n); return 2; }
        for (int p = 0; p < 6; p++) {
            fill_pattern(a, n, p);
            char label[64];
            snprintf(label, sizeof label, "point n=%zu pat=%d", n, p);
            fails += check_against_qsort(a, n, label);
        }
        /* INT 边界 + 随机混入 */
        for (size_t i = 0; i < n; i++)
            a[i] = (xr() & 1u) ? (int)(xr() % 1000u) : (int)(xr() % 1000u);
        a[0] = INT_MIN; a[n / 2] = INT_MAX; a[n - 1] = 0;
        fails += check_against_qsort(a, n, "int-bounds");
        free(a);
        printf("  n=%-8zu 六种分布 + INT 边界对拍完成\n", n);
    }

    /* 3) 旧 ABI 符号 p1_quick_sort 必须就是新内核（经 perf1.o 转调） */
    {
        enum { N = 4096 };
        int a[N], ref[N];
        for (int i = 0; i < N; i++) a[i] = ((i * 37) % 1000) - 500;
        memcpy(ref, a, sizeof a);
        qsort(ref, N, sizeof(int), cmp_int);
        p1_quick_sort(a, N);
        if (memcmp(a, ref, sizeof a) != 0) {
            printf("  FAIL p1_quick_sort ABI 路径结果不对\n");
            fails++;
        }
        /* 旧基线符号仍在且确实是慢实现（至少结果正确） */
        int b[N];
        for (int i = 0; i < N; i++) b[i] = ((i * 31) % 997) - 498;
        memcpy(ref, b, sizeof b);
        qsort(ref, N, sizeof(int), cmp_int);
        p1_quick_sort_naive(b, N);
        if (memcmp(b, ref, sizeof b) != 0) {
            printf("  FAIL p1_quick_sort_naive 基线结果不对\n");
            fails++;
        }
        printf("  p1_quick_sort -> %s；p1_quick_sort_naive 基线保留且正确\n",
               qf_engine_name());
    }

    if (fails == 0) {
        printf("TEST_QUICK_FAST_RESULT PASS\n");
        return 0;
    }
    printf("TEST_QUICK_FAST_RESULT FAIL fails=%d\n", fails);
    return 1;
}
