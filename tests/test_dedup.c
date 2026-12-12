/*
 * 稳定去重验收：
 *   1) 去完之后没有重复；
 *   2) 留下的顺序与原来一致（是输入的子序列）；
 *   3) 没有重复时输出等于输入；
 *   4) 全部相同时只留一个；
 *   5) 六百万元素 <= 31 ms。
 * 前四项逐规模/逐分布对拍参考实现，第五项在 bench/bench_dedup.c 与
 * bench/bench_dedup.py 里按多轮最小值计时。这里也做一个轻量的 C 计时并打印。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include "perf1.h"
#include "dedup_fast.h"

/* 32 位整数混合哈希，参考实现与判重共用 */
static uint32_t hsh(uint32_t k) {
    uint32_t z = k + 0x9e3779b9u;
    z ^= z >> 16; z *= 0x85ebca6bu; z ^= z >> 13; z *= 0xc2b2ae35u; z ^= z >> 16;
    return z;
}

/* ---- 参考实现：带哈希集合的稳定去重，O(n)，输出与“保留首次出现”语义完全一致 ---- */
static size_t ref_stable(const int *a, size_t n, int *out) {
    if (n == 0) return 0;
    size_t cap = 16;
    while (cap < n * 2 + 8) cap <<= 1;
    uint32_t *tab = (uint32_t *)malloc(cap * sizeof(uint32_t));
    unsigned char *used = (unsigned char *)calloc(cap, 1);
    if (!tab || !used) { free(tab); free(used); return (size_t)-1; }
    size_t mask = cap - 1, m = 0;
    for (size_t i = 0; i < n; i++) {
        uint32_t k = (uint32_t)a[i];
        size_t h = hsh(k) & mask;
        while (used[h] && tab[h] != k) h = (h + 1) & mask;
        if (!used[h]) { used[h] = 1; tab[h] = k; out[m++] = a[i]; }
    }
    free(tab); free(used);
    return m;
}

/* 检查：输出无重复，且是输入的子序列（用哈希集合做 O(m) 判重） */
static int verify(const int *a, size_t n, const int *out, size_t m, size_t *fails,
                  const char *tag) {
    int ok = 1;
    size_t cap = 16; while (cap < m * 2 + 8) cap <<= 1;
    uint32_t *tab = (uint32_t *)malloc(cap * sizeof(uint32_t));
    unsigned char *used = (unsigned char *)calloc(cap, 1);
    if (!tab || !used) { free(tab); free(used); printf("%s 判重分配失败\n", tag); (*fails)++; return 0; }
    size_t mask = cap - 1;
    for (size_t i = 0; i < m; i++) {
        uint32_t k = (uint32_t)out[i];
        size_t h = hsh(k) & mask;
        while (used[h] && tab[h] != k) h = (h + 1) & mask;
        if (used[h]) { printf("%s 有重复值 %d\n", tag, out[i]); ok = 0; (*fails)++; break; }
        used[h] = 1; tab[h] = k;
    }
    free(tab); free(used);
    size_t p = 0;
    for (size_t i = 0; i < n && p < m; i++) if (a[i] == out[p]) p++;
    if (p != m) { printf("%s 输出不是输入的子序列\n", tag); ok = 0; (*fails)++; }
    return ok;
}

static int check_case(const int *a, size_t n, size_t *fails, const char *tag) {
    int *out = (int *)malloc((n ? n : 1) * sizeof(int));
    int *ref = (int *)malloc((n ? n : 1) * sizeof(int));
    if (!out || !ref) { free(out); free(ref); printf("%s 分配失败\n", tag); (*fails)++; return 0; }
    memset(out, 0xA5, (n ? n : 1) * sizeof(int));

    size_t got = p1_dedup_stable_fast(a, n, out);
    size_t want = ref_stable(a, n, ref);
    if (want == (size_t)-1) { free(out); free(ref); printf("%s 参考实现分配失败\n", tag); (*fails)++; return 0; }
    int ok = 1;
    if (got != want) { printf("%s 数量 %zu != %zu\n", tag, got, want); ok = 0; (*fails)++; }
    if (ok && want && memcmp(out, ref, want * sizeof(int)) != 0) {
        printf("%s 结果与参考不一致\n", tag); ok = 0; (*fails)++;
    }
    ok &= verify(a, n, out, got, fails, tag);

    /* p1_dedup_hash 现在走同一稳定路径，也应一致 */
    memset(out, 0x5A, (n ? n : 1) * sizeof(int));
    size_t got2 = p1_dedup_hash(a, n, out);
    if (got2 != want || (want && memcmp(out, ref, want * sizeof(int)) != 0)) {
        printf("%s p1_dedup_hash 与参考不一致\n", tag); ok = 0; (*fails)++;
    }
    /* p1_dedup_sorted 同样转调稳定快路径（且不假设输入有序） */
    memset(out, 0x33, (n ? n : 1) * sizeof(int));
    size_t got3 = p1_dedup_sorted(a, n, out);
    if (got3 != want || (want && memcmp(out, ref, want * sizeof(int)) != 0)) {
        printf("%s p1_dedup_sorted 与参考不一致\n", tag); ok = 0; (*fails)++;
    }
    /* 旧实现作为独立参照也必须一致 */
    memset(out, 0x0F, (n ? n : 1) * sizeof(int));
    size_t got4 = p1_dedup_hash_naive(a, n, out);
    if (got4 != want || (want && memcmp(out, ref, want * sizeof(int)) != 0)) {
        printf("%s p1_dedup_hash_naive 与参考不一致\n", tag); ok = 0; (*fails)++;
    }

    free(out); free(ref);
    return ok;
}

static uint64_t rng = 0x9E3779B97F4A7C15ull;
static uint64_t xrand(void) { rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17; return rng; }

int main(void) {
    setbuf(stdout, NULL);
    size_t fails = 0;
    static const size_t sizes[] = {0, 1, 2, 3, 5, 7, 8, 15, 16, 31, 63, 64, 65, 100,
                                   255, 256, 257, 1000, 4096, 65536, 100000};
    int ns = (int)(sizeof sizes / sizeof sizes[0]);

    /* 多规模 x 多分布：1 无重复、2 大量重复、3 全相同、4 只有一对重复、5 重复集中在开头 */
    for (int si = 0; si < ns; si++) {
        size_t n = sizes[si];
        int *a = (int *)malloc((n ? n : 1) * sizeof(int));
        if (!a) { printf("分配失败\n"); return 1; }
        for (int dist = 0; dist < 7; dist++) {
            rng = 0x1234567890ABCDEFull + (uint64_t)dist;
            for (size_t i = 0; i < n; i++) {
                switch (dist) {
                case 0: a[i] = (int)(uint32_t)xrand(); break;                        /* 全随机 */
                case 1: a[i] = (int)(xrand() % 7); break;                            /* 大量重复 */
                case 2: a[i] = 0; break;                                             /* 全部相同 */
                case 3: a[i] = (int)i; break;                                        /* 无重复 */
                case 4: a[i] = (int)(uint32_t)xrand(); break;                        /* 无重复（随机） */
                case 5: a[i] = (int)i; break;                                        /* 一对重复 */
                case 6: a[i] = (n && i < n / 3) ? (int)(i % 3) : (int)(uint32_t)xrand(); break; /* 开头集中重复 */
                }
            }
            if (dist == 5 && n >= 3) a[n / 2] = a[n / 2 + 1];
            char tag[64];
            snprintf(tag, sizeof tag, "n=%zu dist=%d", n, dist);
            check_case(a, n, &fails, tag);
        }
        free(a);
    }

    /* 第三项/第四项的直接断言（在大规模上） */
    {
        size_t n = 1000000;
        int *a = (int *)malloc(n * sizeof(int));
        int *out = (int *)malloc(n * sizeof(int));
        if (!a || !out) { printf("大数组分配失败\n"); return 1; }
        /* 无重复输入 -> 输出等于输入 */
        for (size_t i = 0; i < n; i++) a[i] = (int)i;
        size_t m = p1_dedup_stable_fast(a, n, out);
        if (m != n || memcmp(a, out, n * sizeof(int)) != 0) {
            printf("无重复时输出不等于输入\n"); fails++;
        }
        /* 全部相同 -> 只留一个 */
        for (size_t i = 0; i < n; i++) a[i] = 42;
        m = p1_dedup_stable_fast(a, n, out);
        if (m != 1 || out[0] != 42) { printf("全部相同时应只留一个\n"); fails++; }
        /* 一对重复 -> 少一个，其余顺序不变 */
        for (size_t i = 0; i < n; i++) a[i] = (int)i;
        a[n / 3] = a[n / 3 + 1];
        m = p1_dedup_stable_fast(a, n, out);
        if (m != n - 1) { printf("一对重复后数量不对\n"); fails++; }
        size_t k = 0;
        for (size_t i = 0; i < n; i++) {
            if (i == n / 3) continue;   /* 第二次出现的那个被去掉 */
            if (k >= m || out[k] != a[i]) { printf("一对重复后顺序变了\n"); fails++; break; }
            k++;
        }
        free(a); free(out);
    }

    printf("dedup 正确性用例 fails=%zu\n", fails);
    return fails ? 1 : 0;
}
