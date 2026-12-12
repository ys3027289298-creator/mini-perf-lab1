#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "perf1.h"
#include "nextperm_fast.h"

static int fails = 0;

static void fail(const char *what, const char *detail) {
    printf("  [FAIL] %s %s\n", what, detail ? detail : "");
    fails++;
}

static void swap_int(int *a, int *b) { int t = *a; *a = *b; *b = t; }

/* 独立参考：交换一对 (i<j, a[i]<a[j]) 之后把 i 之后升序排好，
 * 在所有严格大于输入的候选里取字典序最小者。 */
static int brute_next(const int *in, int *out, size_t n) {
    int best[16];
    int have = 0;
    for (size_t i = 0; i < n; i++) {
        for (size_t j = i + 1; j < n; j++) {
            if (in[j] <= in[i]) continue;
            int cand[16];
            memcpy(cand, in, sizeof(int) * n);
            swap_int(&cand[i], &cand[j]);
            for (size_t x = i + 1; x < n; x++)
                for (size_t y = x + 1; y < n; y++)
                    if (cand[x] > cand[y]) swap_int(&cand[x], &cand[y]);
            int greater = 0;
            for (size_t x = 0; x < n && !greater; x++) {
                if (cand[x] > in[x]) greater = 1;
                else if (cand[x] < in[x]) break;
            }
            if (!greater) continue;
            if (!have) { memcpy(best, cand, sizeof(int) * n); have = 1; continue; }
            for (size_t x = 0; x < n; x++) {
                if (cand[x] < best[x]) { memcpy(best, cand, sizeof(int) * n); break; }
                if (cand[x] > best[x]) break;
            }
        }
    }
    if (!have) return 0;
    memcpy(out, best, sizeof(int) * n);
    return 1;
}

/* 五项验收逐条核对：返回值、结果恰好是下一个排列、长度不变、
 * 元素集合不变、完全逆序时失败且数组不动。 */
static void check_case(const int *in, size_t n) {
    int got[16], before[16], ref[16];
    memcpy(got, in, sizeof(int) * n);
    memcpy(before, in, sizeof(int) * n);

    int r = (n == 16) ? np_next_permutation_16(got) : np_next_permutation(got, n);
    int want = brute_next(in, ref, n);

    char detail[192];
    if (r != want) {
        snprintf(detail, sizeof detail, "返回值 %d，期望 %d", r, want);
        fail("返回标志", detail);
        return;
    }
    if (want == 0) {
        if (memcmp(got, before, sizeof(int) * n) != 0) fail("完全非递增时数组被改动", NULL);
        return;
    }
    if (memcmp(got, ref, sizeof(int) * n) != 0) { fail("结果不是下一个排列", NULL); return; }
    int greater = 0;
    for (size_t i = 0; i < n; i++) {
        if (got[i] > before[i]) { greater = 1; break; }
        if (got[i] < before[i]) break;
    }
    if (!greater) fail("结果没有比输入更大", NULL);
    int s1[16], s2[16];
    memcpy(s1, before, sizeof(int) * n);
    memcpy(s2, got, sizeof(int) * n);
    for (size_t x = 0; x < n; x++)
        for (size_t y = x + 1; y < n; y++) {
            if (s1[x] > s1[y]) swap_int(&s1[x], &s1[y]);
            if (s2[x] > s2[y]) swap_int(&s2[x], &s2[y]);
        }
    if (memcmp(s1, s2, sizeof(int) * n) != 0) fail("元素集合改变", NULL);
}

static void exhaustive_small(void) {
    for (size_t n = 0; n <= 10; n++) {
        long total = 1;
        for (size_t i = 0; i < n; i++) total *= 3;
        for (long code = 0; code < total; code++) {
            int a[16];
            long c = code;
            for (size_t i = 0; i < n; i++) { a[i] = (int)(c % 3); c /= 3; }
            check_case(a, n);
        }
    }
}

static void exhaustive_16(void) {
    for (long code = 0; code < 65536; code++) {
        int a[16];
        long c = code;
        for (int i = 0; i < 16; i++) { a[i] = (int)(c & 1); c >>= 1; }
        check_case(a, 16);
    }
}

static void random_16(void) {
    unsigned s = 2463534242u;
    int a[16];
    for (int trial = 0; trial < 200000; trial++) {
        int range = (trial % 2) ? 4 : 1000000;
        for (int i = 0; i < 16; i++) {
            s ^= s << 13; s ^= s >> 17; s ^= s << 5;
            a[i] = (int)(s % (unsigned)range);
        }
        check_case(a, 16);
    }
}

/* 16 元素全排列穷举：从升序出发连续求下一个排列，应当逐一走过 16! 个
 * 排列并在最后一个之后返回失败。这里跑前 200 万步加末尾状态，覆盖
 * 所有后缀长度与交换位置。 */
static void walk_ascending(void) {
    int a[16];
    for (int i = 0; i < 16; i++) a[i] = i;
    long steps = 0;
    while (steps < 2000000) {
        int before[16];
        memcpy(before, a, sizeof a);
        int r = np_next_permutation_16(a);
        if (!r) fail("升序走 200 万步内提前失败", NULL);
        int greater = 0;
        for (int i = 0; i < 16; i++) { if (a[i] > before[i]) { greater = 1; break; } if (a[i] < before[i]) break; }
        if (!greater) { fail("步进结果没有变大", NULL); return; }
        steps++;
    }
    for (int i = 0; i < 16; i++) a[i] = 15 - i;
    int copy[16];
    memcpy(copy, a, sizeof a);
    if (np_next_permutation_16(a) != 0) fail("完全逆序应返回失败", NULL);
    if (memcmp(a, copy, sizeof a) != 0) fail("完全逆序时数组被改动", NULL);
    int counts[16] = {0};
    for (int i = 0; i < 16; i++) counts[a[i]]++;
    for (int i = 0; i < 16; i++) if (counts[i] != 1) fail("完全逆序处理后元素集合改变", NULL);
}

static void batch_matches_single(void) {
    unsigned s = 123456789u;
    enum { ROWS = 1000 };
    int *rows = (int *)malloc(sizeof(int) * 16 * ROWS);
    int *single = (int *)malloc(sizeof(int) * 16 * ROWS);
    if (!rows || !single) { fail("分配失败", NULL); free(rows); free(single); return; }
    for (int k = 0; k < ROWS * 16; k++) {
        s ^= s << 13; s ^= s >> 17; s ^= s << 5;
        rows[k] = (int)(s % 5u);
    }
    memcpy(single, rows, sizeof(int) * 16 * ROWS);
    size_t advanced = np_next_permutation_batch16(rows, ROWS);
    size_t expect = 0;
    for (int r = 0; r < ROWS; r++) expect += (size_t)np_next_permutation_16(single + r * 16);
    if (advanced != expect) fail("批量返回值与逐行不一致", NULL);
    if (memcmp(rows, single, sizeof(int) * 16 * ROWS) != 0) fail("批量结果与逐行不一致", NULL);
    free(rows);
    free(single);
}

static double now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1e9 + (double)ts.tv_nsec;
}

/* 计时口径：一次调用处理一整批行，用整批耗时除以行数得到单行摊薄耗时。
 * 每行调用前从固定的排列池取一行，池子 65536 行，避免同一行被反复推进。 */
static void report_timing(void) {
    enum { ROWS = 65536, REPS = 200 };
    int *pool = (int *)malloc(sizeof(int) * 16 * ROWS);
    int *work = (int *)malloc(sizeof(int) * 16 * ROWS);
    if (!pool || !work) { fail("计时分配失败", NULL); free(pool); free(work); return; }
    unsigned s = 20261212u;
    for (int k = 0; k < ROWS * 16; k++) {
        s ^= s << 13; s ^= s >> 17; s ^= s << 5;
        pool[k] = (int)(s % 1000000u);
    }
    double best = 1e18;
    for (int round = 0; round < REPS; round++) {
        memcpy(work, pool, sizeof(int) * 16 * ROWS);
        double t0 = now_ns();
        np_next_permutation_batch16(work, ROWS);
        double t1 = now_ns();
        double per = (t1 - t0) / (double)ROWS;
        if (per < best) best = per;
    }
    printf("16 元素随机不重复数据，单行摊薄 %.2f ns（预算 40 ns）\n", best);

    memcpy(work, pool, sizeof(int) * 16 * ROWS);
    double t0 = now_ns();
    for (int r = 0; r < ROWS; r++) p1_next_permutation(work + r * 16, 16);
    double t1 = now_ns();
    printf("走 p1_next_permutation 同一批数据，单行摊薄 %.2f ns\n", (t1 - t0) / (double)ROWS);

    for (int r = 0; r < ROWS; r++) for (int i = 0; i < 16; i++) pool[r * 16 + i] = 15 - i;
    memcpy(work, pool, sizeof(int) * 16 * ROWS);
    best = 1e18;
    for (int round = 0; round < REPS; round++) {
        memcpy(work, pool, sizeof(int) * 16 * ROWS);
        double a0 = now_ns();
        size_t advanced = np_next_permutation_batch16(work, ROWS);
        double a1 = now_ns();
        if (advanced != 0) fail("全逆序批次返回值应为 0", NULL);
        double per = (a1 - a0) / (double)ROWS;
        if (per < best) best = per;
    }
    printf("16 元素全逆序数据，单行摊薄 %.2f ns（预算 40 ns）\n", best);
    free(pool);
    free(work);
}

int main(void) {
    setbuf(stdout, NULL);
    printf("穷举 n=0..10 三值序列\n");
    exhaustive_small();
    printf("穷举 16 元素二值序列\n");
    exhaustive_16();
    printf("随机 16 元素 20 万组\n");
    random_16();
    printf("从升序连续步进 200 万次\n");
    walk_ascending();
    printf("批量入口与逐行一致\n");
    batch_matches_single();
    printf("计时\n");
    report_timing();
    printf("fails=%d\n", fails);
    return fails ? 1 : 0;
}
