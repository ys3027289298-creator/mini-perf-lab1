/*
 * p1_is_subset 验收：题面五条判据 + 穷举/随机差分。
 *   1) 差一个元素时返回不是（含“a 多一个副本”的多重集情形）
 *   2) 两条完全一样时返回是
 *   3) 空序列返回是（a 为空；b 为空而 a 非空属于“第一长于第二”，返回不是）
 *   4) 第一条长于第二条时返回不是
 *   5) 四百万规模不超过 29 ms
 *
 * 判定语义是“升序多重集包含”：a 里同一值出现 k 次，b 里至少也要有 k 次。
 * 只判“在 b 里找得到”的成员检查会把 a={1,2,2,3} / b={1,2,3,4} 判成是，
 * 这正是题面“差一个元素却判成了是”的机制，下面单独复现一次。
 *
 * 参考实现两套：O(na*nb) 的 used[] 配对本（与实现思路无关）与旧的两指针
 * 逐个配对版本（回归对拍）。穷举覆盖 {0,1,2} 长度 0..4 的全部有序序列对，
 * 随机对拍覆盖重复值、负数与 INT_MIN/INT_MAX。
 */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
#include <time.h>
#include "perf1.h"

#define N4M 4000000u
#define LIMIT_MS 29.0

#if defined(__SANITIZE_ADDRESS__)
#define TIMING_ENABLED 0
#else
#define TIMING_ENABLED 1
#endif

static int failures;

#define CHECK(cond, msg) do { \
    if (cond) { printf("  PASS %s\n", msg); } \
    else { printf("  FAIL %s\n", msg); failures++; } \
} while (0)

static int cmp_int(const void *x, const void *y) {
    int a = *(const int *)x, b = *(const int *)y;
    return (a > b) - (a < b);
}

/* 参考一：与实现完全独立的 O(na*nb) 多重集配对（每个 b 位置最多用一次）。 */
static int ref_pairing(const int *a, size_t na, const int *b, size_t nb) {
    unsigned char used[64];
    if (na > 64 || nb > 64) return -1;
    memset(used, 0, nb);
    for (size_t i = 0; i < na; i++) {
        size_t j = 0;
        for (; j < nb; j++) if (!used[j] && b[j] == a[i]) { used[j] = 1; break; }
        if (j == nb) return 0;
    }
    return 1;
}

/* 参考二：本仓库改动前的两指针逐个配对实现，原样保留作回归对拍。 */
static int ref_legacy(const int *a, size_t na, const int *b, size_t nb) {
    size_t i = 0, j = 0;
    while (i < na && j < nb) {
        if (a[i] == b[j]) { i++; j++; }
        else if (b[j] < a[i]) j++;
        else return 0;
    }
    return i == na;
}

/* 题面里出错的写法：只判每个 a 元素“在 b 里找得到”，不消费副本。 */
static int membership_only(const int *a, size_t na, const int *b, size_t nb) {
    for (size_t i = 0; i < na; i++) {
        size_t j = 0;
        for (; j < nb; j++) if (b[j] == a[i]) break;
        if (j == nb) return 0;
    }
    return 1;
}

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e3 + ts.tv_nsec / 1e6;
}

static int check_pair(const int *a, size_t na, const int *b, size_t nb,
                      long *mismatch, long *legacy_diff) {
    int got = p1_is_subset(a, na, b, nb);
    int ref = ref_pairing(a, na, b, nb);
    int old = ref_legacy(a, na, b, nb);
    if (ref >= 0 && got != ref) {
        if (*mismatch == 0)
            printf("  首个不一致: na=%zu nb=%zu got=%d ref=%d\n", na, nb, got, ref);
        (*mismatch)++;
        return 1;
    }
    if (got != old) {
        if (*legacy_diff == 0)
            printf("  与改动前实现不一致: na=%zu nb=%zu got=%d legacy=%d\n",
                   na, nb, got, old);
        (*legacy_diff)++;
        return 1;
    }
    return 0;
}

/* 升序枚举：长度 L 在 [0,4]，取值 0..2，非降序。 */
static void enumerate(long *mismatch, long *legacy_diff) {
    int buf[4];
    static int seqs[200][4];
    static size_t lens[200];
    int nseq = 0;
    for (int L = 0; L <= 4; L++) {
        long total = 1;
        for (int k = 0; k < L; k++) total *= 3;
        for (long code = 0; code < total; code++) {
            long x = code;
            for (int k = 0; k < L; k++) { buf[k] = (int)(x % 3); x /= 3; }
            qsort(buf, L, sizeof(int), cmp_int);
            memcpy(seqs[nseq], buf, (size_t)L * sizeof(int));
            lens[nseq] = (size_t)L;
            nseq++;
        }
    }
    for (int i = 0; i < nseq; i++)
        for (int j = 0; j < nseq; j++)
            check_pair(seqs[i], lens[i], seqs[j], lens[j], mismatch, legacy_diff);
}

static void random_fuzz(long *mismatch, long *legacy_diff, int rounds) {
    int a[32], b[32];
    static const int pool[] = { INT_MIN, -1000, -7, -1, 0, 0, 0, 1, 2, 5, 42, 1000, INT_MAX };
    const int P = (int)(sizeof pool / sizeof pool[0]);
    srand(20261212);
    for (int t = 0; t < rounds; t++) {
        size_t na = (size_t)(rand() % 33), nb = (size_t)(rand() % 33);
        for (size_t i = 0; i < na; i++) a[i] = pool[rand() % P];
        for (size_t j = 0; j < nb; j++) b[j] = pool[rand() % P];
        qsort(a, na, sizeof(int), cmp_int);
        qsort(b, nb, sizeof(int), cmp_int);
        check_pair(a, na, b, nb, mismatch, legacy_diff);
    }
}

static int *make_arith(size_t n, int start, int step) {
    int *v = (int *)malloc((n ? n : 1) * sizeof(int));
    if (!v) { printf("分配失败\n"); exit(2); }
    for (size_t i = 0; i < n; i++) v[i] = start + (int)i * step;
    return v;
}

static void timed_call(const int *a, size_t na, const int *b, size_t nb,
                       int expect, const char *tag) {
    int r = p1_is_subset(a, na, b, nb);      /* 预热：首次缺页不计入 */
    double best = 1e9;
    for (int rep = 0; rep < 7; rep++) {
        double t0 = now_ms();
        r = p1_is_subset(a, na, b, nb);
        double dt = now_ms() - t0;
        if (dt < best) best = dt;
    }
    if (r != expect) {
        printf("  FAIL %s: 结果 %d，期望 %d\n", tag, r, expect);
        failures++;
    }
#if TIMING_ENABLED
    printf("  %-34s r=%d  最佳 %7.3f ms (限 %.0f)\n", tag, r, best, LIMIT_MS);
    if (best > LIMIT_MS) { printf("  FAIL %s: 超时 %.3f ms\n", tag, best); failures++; }
#else
    printf("  %-34s r=%d  (ASan 构建，跳过计时)\n", tag, r);
#endif
}

int main(void) {
    setbuf(stdout, NULL);

    /* ---------- 报障机制复现 ---------- */
    printf("== 报障机制 ==\n");
    {
        int a[] = {1, 2, 2, 3}, b[] = {1, 2, 3, 4};
        int m = membership_only(a, 4, b, 4);
        int s = p1_is_subset(a, 4, b, 4);
        printf("  a={1,2,2,3} b={1,2,3,4}: 成员检查=%d 多重集判定=%d\n", m, s);
        CHECK(m == 1 && s == 0, "只判“找得到”会把差一个副本判成是，多重集判定给出不是");
    }

    /* ---------- 五项判据的小规模定向用例 ---------- */
    printf("== 五项判据（定向用例） ==\n");
    {
        /* 1) 差一个元素：末尾不同 / 中间缺一个不同值 / 多一个副本 */
        int e1a[] = {1, 2, 3, 4}, e1b[] = {1, 2, 3, 5};
        CHECK(p1_is_subset(e1a, 4, e1b, 4) == 0, "差一个元素（末尾不同）返回不是");
        int e2a[] = {1, 2, 4, 5}, e2b[] = {1, 2, 3, 5};
        CHECK(p1_is_subset(e2a, 4, e2b, 4) == 0, "差一个元素（中间不同）返回不是");
        int e3a[] = {1, 1, 2, 3}, e3b[] = {1, 2, 3, 4};
        CHECK(p1_is_subset(e3a, 4, e3b, 4) == 0, "差一个副本（重复值）返回不是");

        /* 2) 完全一样 */
        int s1[] = {-3, -1, 0, 0, 7, 42};
        CHECK(p1_is_subset(s1, 6, s1, 6) == 1, "两条完全一样返回是");
        int dup[] = {5, 5, 5};
        CHECK(p1_is_subset(dup, 3, dup, 3) == 1, "全等重复序列返回是");

        /* 3) 空序列 */
        int any[] = {1, 2, 3};
        CHECK(p1_is_subset(any, 0, any, 3) == 1, "空序列返回是");
        CHECK(p1_is_subset(any, 0, any, 0) == 1, "两条都空返回是");
        CHECK(p1_is_subset(NULL, 0, NULL, 0) == 1, "空指针 + 长度 0 返回是");

        /* 4) 第一条长于第二条 */
        int l1[] = {1, 2, 3, 4}, l2[] = {1, 2, 3};
        CHECK(p1_is_subset(l1, 4, l2, 3) == 0, "第一长于第二返回不是");
        CHECK(p1_is_subset(l2, 3, l1, 4) == 1, "第一短于第二且是前缀返回是");

        /* b 为空而 a 非空：第一长于第二 -> 不是 */
        CHECK(p1_is_subset(any, 3, any, 0) == 0, "第二为空而第一非空返回不是");
    }

    /* ---------- 穷举与随机差分 ---------- */
    printf("== 差分对拍 ==\n");
    {
        long mismatch = 0, legacy_diff = 0;
        enumerate(&mismatch, &legacy_diff);
        CHECK(mismatch == 0, "穷举 {0,1,2} 长度 0..4 的全部有序序列对与 O(n*m) 参考一致");
        CHECK(legacy_diff == 0, "穷举结果与改动前两指针实现逐例一致");
        mismatch = legacy_diff = 0;
        random_fuzz(&mismatch, &legacy_diff, 100000);
        CHECK(mismatch == 0, "10 万组随机（重复值/负数/INT_MIN/INT_MAX）与参考一致");
        CHECK(legacy_diff == 0, "10 万组随机与改动前实现逐例一致");
    }

    /* ---------- 四百万规模：结果与 29 ms 门禁 ---------- */
    printf("== 四百万规模 ==\n");
    {
        const size_t n = N4M;
        int *a = make_arith(n, 0, 1);                 /* 0..n-1 */
        int *b = make_arith(n, 0, 1);
        timed_call(a, n, b, n, 1, "完全一样");

        b[n - 1] = (int)(n);                          /* 末尾换成一个更大的值 */
        timed_call(a, n, b, n, 0, "差一个元素（末尾）");
        b[n - 1] = (int)(n - 1);

        b[n / 2] = b[n / 2 - 1];                      /* 中间少一个值、多一个副本 */
        timed_call(a, n, b, n, 0, "差一个元素（中间，重复值）");
        b[n / 2] = (int)(n / 2);

        timed_call(a, n, b, n - 1, 0, "第一比第二长一个");
        timed_call(a, 0, b, n, 1, "空序列");
        timed_call(a, n, b, n, 1, "等长前缀恢复后完全一样");

        int *prefix = (int *)malloc((n + 1) * sizeof(int));
        int *all_same_a = make_arith(n, 7, 0);
        int *all_same_b = make_arith(n, 7, 0);
        int *odd = make_arith(n, 1, 2);
        int *evens = make_arith(n, 0, 2);
        int *doubled = make_arith(2 * n, 0, 1);       /* 0..2n-1，a=偶数位 */
        if (!prefix) { printf("分配失败\n"); return 2; }
        memcpy(prefix, a, n * sizeof(int));
        prefix[n] = (int)n;

        timed_call(a, n, prefix, n + 1, 1, "第一条是第二条的前缀");
        timed_call(all_same_a, n, all_same_b, n, 1, "全部相同值");
        timed_call(evens, n, doubled, 2 * n, 1, "偶数序列含于 0..2n-1");
        timed_call(odd, n, evens, n, 0, "完全不重叠");

#if TIMING_ENABLED
        /* 规模翻倍仍线性：2M / 8M 的等长比较 */
        {
            size_t m2 = 2000000u, m8 = 8000000u;
            int *a2 = make_arith(m2, 0, 1), *b2 = make_arith(m2, 0, 1);
            timed_call(a2, m2, b2, m2, 1, "两百万：完全一样");
            free(a2); free(b2);
            int *a8 = make_arith(m8, 0, 1), *b8 = make_arith(m8, 0, 1);
            timed_call(a8, m8, b8, m8, 1, "八百万：完全一样");
            free(a8); free(b8);
        }
#endif

        free(a); free(b); free(prefix);
        free(all_same_a); free(all_same_b);
        free(odd); free(evens); free(doubled);
    }

    if (failures) { printf("\n%d 项未通过\n", failures); return 1; }
    printf("\n全部通过\n");
    return 0;
}
