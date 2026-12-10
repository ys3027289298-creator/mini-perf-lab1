/* p1_sort_fast 的 C 侧自检：正确性（多分布 + 边界）、幂等、不改无关内存。
 *
 * 用 ASan/UBSan 跑 make MODE=asan test 可一并检查越界与未定义行为。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
#include "perf1_fast.h"

static int cmp_int(const void *a, const void *b) {
    int x = *(const int *)a, y = *(const int *)b;
    return (x > y) - (x < y);
}

static unsigned rng_state = 88172645463325252u;
static unsigned xrand(void) {
    unsigned x = rng_state;
    x ^= x << 13; x ^= x >> 7; x ^= x << 17;
    rng_state = x;
    return x;
}

static int fails = 0;

static void check_case(const char *name, size_t n, int (*gen)(float)) {
    int *a = (int *)malloc(n * sizeof(int));
    int *ref = (int *)malloc(n * sizeof(int));
    if (!a || !ref) { printf("malloc 失败\n"); exit(2); }
    for (size_t i = 0; i < n; i++) a[i] = gen((float)i);
    memcpy(ref, a, n * sizeof(int));
    qsort(ref, n, sizeof(int), cmp_int);
    p1_sort_fast(a, n);
    if (memcmp(a, ref, n * sizeof(int)) != 0) {
        printf("结果不对：%s n=%zu\n", name, n);
        fails++;
    }
    if (!p1_sort_fast_is_sorted(a, n)) {
        printf("结果非升序：%s n=%zu\n", name, n);
        fails++;
    }
    free(a); free(ref);
}

/* 各分布生成器 */
static int g_full(float i) { (void)i; return (int)xrand(); }
static int g_wide(float i) { return (int)(xrand() % 2000001u) - 1000000; }
static int g_narrow(float i) { return (int)(xrand() % 1000u); }
static int g_asc(float i) { return (int)i; }
static int g_desc(float i) { return INT_MAX - (int)i; }
static int g_equal(float i) { (void)i; return 7; }
static int g_extreme(float i) { return ((int)i & 1) ? INT_MAX : INT_MIN; }
static int g_two_values(float i) { return ((int)i & 1) ? 5 : -5; }
static int g_dups(float i) { return (int)(xrand() % 7u); }

int main(void) {
    setbuf(stdout, NULL);
    const size_t sizes[] = {0, 1, 2, 3, 4, 15, 16, 47, 48, 49, 100, 257, 1000,
                            4097, 100000};
    const char *names[] = {"全范围", "宽域随机", "窄域随机", "升序", "逆序",
                           "全相等", "两极端值", "两值", "七种取值"};
    int (*gens[])(float) = {g_full, g_wide, g_narrow, g_asc, g_desc,
                            g_equal, g_extreme, g_two_values, g_dups};
    for (size_t g = 0; g < sizeof(gens) / sizeof(gens[0]); g++)
        for (size_t s = 0; s < sizeof(sizes) / sizeof(sizes[0]); s++)
            check_case(names[g], sizes[s], gens[g]);

    /* 幂等：同一批排两次结果逐位一致 */
    {
        const size_t n = 5000;
        int *a = (int *)malloc(n * sizeof(int));
        for (size_t i = 0; i < n; i++) a[i] = g_wide((float)i);
        p1_sort_fast(a, n);
        int *first = (int *)malloc(n * sizeof(int));
        memcpy(first, a, n * sizeof(int));
        p1_sort_fast(a, n);
        if (memcmp(a, first, n * sizeof(int)) != 0) {
            printf("同批排两次结果不同\n");
            fails++;
        }
        free(first); free(a);
    }

    printf("test_fast: %s（fails=%d）\n", fails ? "失败" : "全部通过", fails);
    return fails ? 1 : 0;
}
