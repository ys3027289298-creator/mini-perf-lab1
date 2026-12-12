/* 三色划分（荷兰国旗）验收：正确性 + 规模 + 耗时 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "perf1.h"

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e3 + ts.tv_nsec / 1e6;
}

static unsigned rng_state = 0x12345678u;
static unsigned xrnd(void) {
    unsigned x = rng_state;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    rng_state = x;
    return x;
}

/* 只含 values 中给定的若干种值（1、2 或 3 种） */
static void fill(int *a, size_t n, const int *values, int nv) {
    for (size_t i = 0; i < n; i++) a[i] = values[xrnd() % (unsigned)nv];
}

static int check_segments(const int *a, size_t n, size_t *cnt) {
    size_t c0 = 0, c1 = 0, c2 = 0;
    size_t i = 0;
    while (i < n && a[i] == 0) { c0++; i++; }
    while (i < n && a[i] == 1) { c1++; i++; }
    while (i < n && a[i] == 2) { c2++; i++; }
    if (i != n) return 0;                /* 顺序被打破：中段混进了别的值 */
    if (cnt) { cnt[0] = c0; cnt[1] = c1; cnt[2] = c2; }
    return 1;
}

static int run_case(size_t n, const int *vals, int nv, const char *tag) {
    int *a = malloc(n * sizeof(int));
    if (!a) { printf("%-18s n=%zu 分配失败\n", tag, n); return 1; }
    fill(a, n, vals, nv);

    size_t before[3] = {0, 0, 0};
    for (size_t i = 0; i < n; i++) before[a[i]]++;

    double t0 = now_ms();
    p1_dutch_flag(a, n, 1);
    double t1 = now_ms();

    size_t after[3] = {0, 0, 0};
    int ok_seg = check_segments(a, n, after);
    int ok_cnt = before[0] == after[0] && before[1] == after[1] && before[2] == after[2];
    int ok_sum = after[0] + after[1] + after[2] == n;

    printf("%-18s n=%9zu  零=%9zu 一=%9zu 二=%9zu  分段=%s 计数=%s 总数=%s  %7.2f ms\n",
           tag, n, after[0], after[1], after[2],
           ok_seg ? "OK" : "FAIL", ok_cnt ? "OK" : "FAIL", ok_sum ? "OK" : "FAIL",
           t1 - t0);

    free(a);
    return (ok_seg && ok_cnt && ok_sum) ? 0 : 1;
}

int main(void) {
    int fails = 0;
    int all3[] = {0, 1, 2};
    int v01[]  = {0, 1};
    int v12[]  = {1, 2};
    int v02[]  = {0, 2};

    /* 小样本穷举式随机压测：三种值、两种值都要过 */
    rng_state = 1u;
    for (int rep = 0; rep < 2000; rep++) {
        size_t n = (size_t)(xrnd() % 500) + 1;
        int *a = malloc(n * sizeof(int));
        fill(a, n, all3, 3);
        size_t b[3] = {0}; for (size_t i = 0; i < n; i++) b[a[i]]++;
        p1_dutch_flag(a, n, 1);
        size_t c[3];
        if (!check_segments(a, n, c) || b[0] != c[0] || b[1] != c[1] || b[2] != c[2]) {
            printf("小样本压测 FAIL at rep=%d n=%zu\n", rep, n);
            fails++;
        }
        free(a);
    }
    printf("小样本随机压测 2000 轮完成\n\n");

    struct { const char *tag; const int *vals; int nv; } cases[] = {
        {"三值 0/1/2", all3, 3},
        {"两值 0/1",   v01,  2},
        {"两值 1/2",   v12,  2},
        {"两值 0/2",   v02,  2},
    };
    size_t sizes[] = {21000000, 42000000};
    for (size_t s = 0; s < sizeof(sizes) / sizeof(sizes[0]); s++)
        for (size_t k = 0; k < sizeof(cases) / sizeof(cases[0]); k++)
            fails += run_case(sizes[s], cases[k].vals, cases[k].nv, cases[k].tag);

    printf("\n%s\n", fails ? "结论: FAIL" : "结论: 全部通过");
    return fails ? 1 : 0;
}
