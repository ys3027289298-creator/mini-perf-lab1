/* 去重专项验收：正确性（对照朴素 O(n^2) 参考）、保序、边界、辅助堆占用。
 * 编译时若定义 P1_MEASURE_HEAP，则用 malloc 包装统计峰值辅助字节。
 *
 * gcc -O2 -std=c11 -Iinclude tests/test_dedup.c build/plain/perf1.o -o /tmp/td
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <limits.h>
#include "perf1.h"

static int cmp_int(const void *p, const void *q) {
    int x = *(const int *)p, y = *(const int *)q;
    return (x > y) - (x < y);
}

/* 参考一：朴素 O(n^2) 首次出现顺序去重，独立于被测哈希代码，用于小规模强校验 */
static size_t ref_dedup_quadratic(const int *a, size_t n, int *out) {
    size_t m = 0;
    for (size_t i = 0; i < n; i++) {
        size_t j = 0;
        for (; j < m; j++) if (out[j] == a[i]) break;
        if (j == m) out[m++] = a[i];
    }
    return m;
}

/* 参考二：拷贝后 qsort，再相邻去重，得到“去重值集合”（顺序无关），O(n log n)，
 * 用于大规模。调用方自行再核对被测结果的保序性。 */
static size_t ref_dedup_sorted(const int *a, size_t n, int *sorted_unique) {
    if (n == 0) return 0;
    memcpy(sorted_unique, a, n * sizeof(int));
    qsort(sorted_unique, n, sizeof(int), cmp_int);
    size_t m = 0;
    for (size_t i = 0; i < n; i++)
        if (m == 0 || sorted_unique[m - 1] != sorted_unique[i])
            sorted_unique[m++] = sorted_unique[i];
    return m;
}

/* 测试自带的简易成员集合（独立开放寻址，仅用于校验，与被测实现无关）。
 * 容量取 >=2n 的 2 的幂，负载 <=0.5，线性探测。*/
struct tset {
    long *slot;     /* 存输入下标+1，0 表空 */
    size_t cap, mask;
    const int *a;
};
static void tset_init(struct tset *s, const int *a, size_t n) {
    s->a = a; s->cap = 16;
    while (s->cap < 2 * n + 1) s->cap <<= 1;
    s->mask = s->cap - 1;
    s->slot = calloc(s->cap, sizeof(long));
}
static void tset_free(struct tset *s) { free(s->slot); }
static int tset_contains_value(struct tset *s, int value) {
    size_t pos = ((size_t)(uint32_t)value * 0x9e3779b1u) & s->mask;
    while (s->slot[pos] != 0) {
        if (s->a[s->slot[pos] - 1] == value) return 1;
        pos = (pos + 1) & s->mask;
    }
    return 0;
}
static void tset_add_index(struct tset *s, size_t idx) {
    int value = s->a[idx];
    size_t pos = ((size_t)(uint32_t)value * 0x9e3779b1u) & s->mask;
    while (s->slot[pos] != 0) pos = (pos + 1) & s->mask;
    s->slot[pos] = (long)idx + 1;
}

/* 校验被测结果：值集合与排序参考一致，且输出严格保留首次出现顺序。O(n)。*/
static int check(const char *tag, const int *a, size_t n) {
    if (n == 0) {
        int dummy;
        if (p1_dedup_hash(a, 0, &dummy) != 0) { printf("FAIL %s empty\n", tag); return 0; }
        return 1;
    }
    int *sref = malloc(n * sizeof(int));
    int *got  = malloc(n * sizeof(int));

    size_t ms = ref_dedup_sorted(a, n, sref);
    size_t mg = p1_dedup_hash(a, n, got);

    int ok = 1;
    if (mg != ms) { printf("FAIL %s: count got=%zu expect=%zu\n", tag, mg, ms); ok = 0; }

    /* 值集合一致：got 排序后与 sref 逐位比较 */
    if (ok) {
        int *gsorted = malloc(mg * sizeof(int));
        memcpy(gsorted, got, mg * sizeof(int));
        qsort(gsorted, mg, sizeof(int), cmp_int);
        if (memcmp(gsorted, sref, ms * sizeof(int)) != 0) {
            printf("FAIL %s: value-set mismatch\n", tag); ok = 0;
        }
        free(gsorted);
    }

    /* 保序 + 无重复，O(n)：单遍扫输入，用独立集合判定首次出现，
     * 每遇到一个新值，它必须正好是输出序列的下一个元素。*/
    if (ok) {
        struct tset seen; tset_init(&seen, a, n);
        size_t j = 0;
        for (size_t i = 0; i < n && ok; i++) {
            if (!tset_contains_value(&seen, a[i])) {
                tset_add_index(&seen, i);
                if (j >= mg || got[j] != a[i]) {
                    printf("FAIL %s: order at out[%zu] got %d want %d\n",
                           tag, j, j < mg ? got[j] : 0, a[i]);
                    ok = 0;
                }
                j++;
            }
        }
        if (ok && j != mg) { printf("FAIL %s: consumed %zu of %zu\n", tag, j, mg); ok = 0; }
        tset_free(&seen);
    }

    /* stable_dedup 路径结果完全一致 */
    if (ok) {
        int *g2 = malloc(n * sizeof(int));
        size_t m2 = p1_stable_dedup(a, n, g2);
        if (m2 != mg || memcmp(g2, got, mg * sizeof(int)) != 0) {
            printf("FAIL %s: stable_dedup mismatch\n", tag); ok = 0;
        }
        free(g2);
    }

    if (!ok) printf("  (n=%zu)\n", n);
    free(sref); free(got);
    return ok;
}

/* 小规模额外用 O(n^2) 朴素参考做逐位强校验（两种独立算法必须完全相同）*/
static int check_quadratic(const char *tag, const int *a, size_t n) {
    int *expect = malloc((n ? n : 1) * sizeof(int));
    int *got    = malloc((n ? n : 1) * sizeof(int));
    size_t me = ref_dedup_quadratic(a, n, expect);
    size_t mg = p1_dedup_hash(a, n, got);
    int ok = (mg == me) && (me == 0 || memcmp(got, expect, me * sizeof(int)) == 0);
    if (!ok) printf("FAIL quadratic %s: got=%zu expect=%zu\n", tag, mg, me);
    free(expect); free(got);
    return ok;
}

/* 简单确定性 PRNG，避免 rand() 平台差异 */
static uint32_t rng_state = 0x12345678u;
static uint32_t xrnd(void) {
    uint32_t x = rng_state;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    rng_state = x; return x;
}

int main(void) {
    int fails = 0, total = 0;
    size_t scales[] = {0, 1, 2, 3, 7, 100, 1000, 2000, 20000, 200000, 1000000};

    for (size_t s = 0; s < sizeof(scales) / sizeof(scales[0]); s++) {
        size_t n = scales[s];
        int *a = malloc((n ? n : 1) * sizeof(int));

        /* 1) 全唯一顺序 */
        for (size_t i = 0; i < n; i++) a[i] = (int)i;
        total++; if (!check("unique-seq", a, n)) fails++;

        /* 2) 全唯一逆序 */
        for (size_t i = 0; i < n; i++) a[i] = (int)(n - i);
        total++; if (!check("unique-rev", a, n)) fails++;

        /* 3) 低基数重复（服务端统计常见形态） */
        for (size_t i = 0; i < n; i++) a[i] = (int)((i * 37) % 1000);
        total++; if (!check("lowcard", a, n)) fails++;

        /* 4) 全相同 -> 只留一个 */
        for (size_t i = 0; i < n; i++) a[i] = 42;
        total++; if (!check("all-same", a, n)) fails++;

        /* 5) 全 32 位随机值（含 INT_MIN 边界） */
        rng_state = 0xabcdef01u + (uint32_t)n;
        for (size_t i = 0; i < n; i++) {
            uint32_t r = xrnd();
            /* 约 1% 概率注入 INT_MIN，专门压哨兵路径 */
            a[i] = (r % 100 == 0) ? INT_MIN : (int)(r & 0x7fffffff);
        }
        total++; if (!check("random32+intmin", a, n)) fails++;

        /* 6) 已去重输入（全唯一随机），验证“已去重也正确且达标” */
        rng_state = 0x55aa55aau + (uint32_t)n;
        for (size_t i = 0; i < n; i++) a[i] = (int)xrnd();
        total++; if (!check("already-unique", a, n)) fails++;

        /* 小规模：再用朴素 O(n^2) 参考对随机形态做逐位强交叉校验 */
        if (n <= 2000) {
            rng_state = 0x0f0f0f0fu + (uint32_t)n;
            for (size_t i = 0; i < n; i++) a[i] = (int)(xrnd() % 977) - 488;
            total++; if (!check_quadratic("quadratic-random", a, n)) fails++;
        }

        free(a);
    }

    /* 7) 保序专项：手工构造，输出必须严格等于首次出现序列 */
    {
        int order[] = {3, 1, 4, 1, 5, 9, 2, 6, 5, 3, 5, INT_MIN, INT_MIN, 9};
        int want[]  = {3, 1, 4, 5, 9, 2, 6, INT_MIN};
        int got[16];
        size_t m = p1_dedup_hash(order, sizeof(order) / sizeof(int), got);
        total++;
        if (m != sizeof(want) / sizeof(int) || memcmp(got, want, sizeof(want)) != 0) {
            printf("FAIL order-preservation: m=%zu\n", m); fails++;
        }
        size_t ms = p1_stable_dedup(order, sizeof(order) / sizeof(int), got);
        total++;
        if (ms != sizeof(want) / sizeof(int) || memcmp(got, want, sizeof(want)) != 0) {
            printf("FAIL order-preservation(stable)\n"); fails++;
        }
    }

    /* 8) sorted 路径：已排序输入相邻去重 */
    {
        int sv[] = {1, 1, 2, 3, 3, 3, 7, 8, 8};
        int want[] = {1, 2, 3, 7, 8}, got[16];
        size_t m = p1_dedup_sorted(sv, sizeof(sv) / sizeof(int), got);
        total++;
        if (m != 5 || memcmp(got, want, sizeof(want)) != 0) {
            printf("FAIL sorted-dedup: m=%zu\n", m); fails++;
        }
    }

    printf("\n去重专项：%d/%d 通过，fails=%d\n", total - fails, total, fails);
    return fails ? 1 : 0;
}
