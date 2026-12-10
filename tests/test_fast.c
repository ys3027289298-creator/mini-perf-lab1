/*
 * test_fast.c —— p1_fast_sort / p1_radix_sort_buf / p1_msd_radix_inplace
 * 的正确性自检：
 *   - 小规模穷举所有序列（含负数、重复值）；
 *   - INT 边界值；
 *   - 多规模 × 多分布与 qsort 逐元素对拍；
 *   - 门 2：全相同输入排序后与原输入逐个字节相等。
 * 退出码非 0 即有失败，供 `make test` / ASan 构建使用。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <limits.h>
#include "p1_fast.h"

static int g_fails = 0;

static int cmp_int(const void *x, const void *y) {
    int a = *(const int *)x, b = *(const int *)y;
    return (a > b) - (a < b);
}

static int is_ascending(const int *a, size_t n) {
    for (size_t i = 1; i < n; i++)
        if (a[i - 1] > a[i]) return 0;
    return 1;
}

static void check_sorted(const char *tag, const int *orig, int *work, size_t n) {
    int *ref = malloc(n ? n * sizeof(int) : 1);
    if (!ref) { printf("OOM\n"); exit(2); }
    memcpy(ref, orig, n * sizeof(int));
    qsort(ref, n, sizeof(int), cmp_int);
    if (!is_ascending(work, n) || memcmp(work, ref, n * sizeof(int)) != 0) {
        printf("FAIL %s n=%zu\n", tag, n);
        g_fails++;
    }
    free(ref);
}

/* 穷举 alphabet[0..na-1] 上长度 n 的全部序列 */
static void exhaustive(const int *alph, int na, int n, int use_buf) {
    long total = 1;
    for (int i = 0; i < n; i++) total *= na;
    int *seq = malloc((size_t)(n ? n : 1) * sizeof(int));
    int *work = malloc((size_t)(n ? n : 1) * sizeof(int));
    int *buf = malloc((size_t)(n ? n : 1) * sizeof(int));
    if (!seq || !work || !buf) { printf("OOM\n"); exit(2); }
    for (long code = 0; code < total; code++) {
        long c = code;
        for (int i = 0; i < n; i++) { seq[i] = alph[c % na]; c /= na; }
        memcpy(work, seq, (size_t)n * sizeof(int));
        if (use_buf) p1_radix_sort_buf(work, (size_t)n, buf);
        else p1_fast_sort(work, (size_t)n);
        check_sorted(use_buf ? "exh-buf" : "exh-fast", seq, work, (size_t)n);
        /* 降级路径也顺带验一遍（n 很小，走插入/AF 小区间） */
        memcpy(work, seq, (size_t)n * sizeof(int));
        p1_msd_radix_inplace(work, (size_t)n);
        check_sorted("exh-msd", seq, work, (size_t)n);
    }
    free(seq); free(work); free(buf);
}

static unsigned g_rng = 0x12345678u;
static unsigned xr(void) {
    unsigned x = g_rng; x ^= x << 13; x ^= x >> 17; x ^= x << 5; g_rng = x; return x;
}

static void gen_pattern(int pat, int *a, size_t n) {
    g_rng = 0x12345678u ^ (unsigned)pat * 2654435761u;
    for (size_t i = 0; i < n; i++) {
        switch (pat) {
        case 0: a[i] = (int)xr(); break;                                  /* 全范围 */
        case 1: a[i] = (int)((i * 37u) % 1000u); break;                  /* 仓库 bench 模式 */
        case 2: a[i] = (int)((i * 37u) % 100u) - 50; break;              /* 测试模式 ±50 */
        case 3: a[i] = (int)(xr() % 1000000u) - 500000; break;
        case 4: a[i] = 42; break;                                         /* 全相同 */
        case 5: a[i] = (int)(n - i); break;                               /* 逆序 */
        case 6: a[i] = (int)(xr() % 4u); break;                           /* 极小基数 */
        case 7: a[i] = (int)(xr() % 100000u); break;
        }
    }
}

int main(void) {
    setbuf(stdout, NULL);

    /* 1) 穷举小序列 */
    {
        int a3[] = {-1, 0, 1};
        for (int n = 0; n <= 8; n++) exhaustive(a3, 3, n, 0);
        int a4[] = {0, 1, 2, 3};
        for (int n = 0; n <= 6; n++) exhaustive(a4, 4, n, 1);
    }
    printf("exhaustive small sequences done, fails=%d\n", g_fails);

    /* 2) INT 边界值的各种排列 */
    {
        int edges[] = {INT_MIN, INT_MIN + 1, -2, -1, 0, 1, 2, INT_MAX - 1, INT_MAX};
        enum { NE = (int)(sizeof edges / sizeof edges[0]) };
        for (int perm = 0; perm < 6; perm++) {
            int e[NE], w[NE];
            memcpy(e, edges, sizeof e);
            for (int i = NE - 1; i > 0; i--) {
                unsigned r = xr() % (unsigned)(i + 1);
                int t = e[i]; e[i] = e[r]; e[r] = t;
            }
            memcpy(w, e, sizeof e);
            p1_fast_sort(w, (size_t)NE);
            check_sorted("edges-fast", e, w, (size_t)NE);
            memcpy(w, e, sizeof e);
            int buf[NE];
            p1_radix_sort_buf(w, (size_t)NE, buf);
            check_sorted("edges-buf", e, w, (size_t)NE);
        }
        printf("int edge cases done, fails=%d\n", g_fails);
    }

    /* 3) 多规模 × 多分布对拍（含两个性能门规模） */
    static const size_t SIZES[] = {0, 1, 2, 3, 15, 16, 31, 32, 33, 64, 257,
                                   1000, 4100, 8200, 100000, 380000};
    for (size_t si = 0; si < sizeof SIZES / sizeof SIZES[0]; si++) {
        size_t n = SIZES[si];
        int *base = malloc((n ? n : 1) * sizeof(int));
        int *work = malloc((n ? n : 1) * sizeof(int));
        int *buf = malloc((n ? n : 1) * sizeof(int));
        if (!base || !work || !buf) { printf("OOM\n"); return 2; }
        for (int pat = 0; pat < 8; pat++) {
            gen_pattern(pat, base, n);
            memcpy(work, base, n * sizeof(int));
            p1_fast_sort(work, n);
            check_sorted("diff-fast", base, work, n);

            memcpy(work, base, n * sizeof(int));
            p1_radix_sort_buf(work, n, buf);
            check_sorted("diff-buf", base, work, n);

            memcpy(work, base, n * sizeof(int));
            p1_msd_radix_inplace(work, n);
            check_sorted("diff-msd", base, work, n);
        }
        free(base); free(work); free(buf);
    }
    printf("differential sweep done, fails=%d\n", g_fails);

    /* 4) 门 2：全相同输入，输出与原输入逐个相等（字节级） */
    static const size_t G2[] = {1, 2, 4100, 380000};
    static const int VALS[] = {0, 7, -1, INT_MIN, INT_MAX};
    for (size_t gi = 0; gi < sizeof G2 / sizeof G2[0]; gi++) {
        size_t n = G2[gi];
        int *orig = malloc(n * sizeof(int));
        int *work = malloc(n * sizeof(int));
        if (!orig || !work) { printf("OOM\n"); return 2; }
        for (size_t vi = 0; vi < sizeof VALS / sizeof VALS[0]; vi++) {
            for (size_t i = 0; i < n; i++) { orig[i] = VALS[vi]; work[i] = VALS[vi]; }
            p1_fast_sort(work, n);
            if (memcmp(work, orig, n * sizeof(int)) != 0) {
                printf("FAIL gate2 all-equal identity n=%zu val=%d\n", n, VALS[vi]);
                g_fails++;
            }
        }
        free(orig); free(work);
    }
    printf("gate2 all-equal identity done, fails=%d\n", g_fails);

    if (g_fails == 0) printf("test_fast: ALL PASS\n");
    else printf("test_fast: %d FAILURES\n", g_fails);
    return g_fails ? 1 : 0;
}
