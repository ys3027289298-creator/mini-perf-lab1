/*
 * test_kth.c —— perf lab 2 第 K 小路径的正确性与批 ABI 自检。
 * 与 tests/test_perf1.c 一样：失败计数，退出码即结论。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <limits.h>
#include "kth.h"
#include "perf1.h"

static int fails = 0;

static int cmp_int(const void *x, const void *y) {
    int a = *(const int *)x, b = *(const int *)y;
    return (a > b) - (a < b);
}

static void check(int cond, const char *msg) {
    if (!cond) { printf("  [FAIL] %s\n", msg); fails++; }
}

/* 用 qsort 参考实现核对 p2_kth_select 在指定 k 上的结果 */
static void expect_kth(const int *src, size_t n, size_t k, const char *tag) {
    int *ref = (int *)malloc(n * sizeof(int));
    int *w = (int *)malloc(n * sizeof(int));
    if (!ref || !w) { printf("oom\n"); exit(2); }
    memcpy(ref, src, n * sizeof(int));
    qsort(ref, n, sizeof(int), cmp_int);
    memcpy(w, src, n * sizeof(int));
    int got = p2_kth_select(w, n, k);
    char msg[160];
    snprintf(msg, sizeof msg, "%s n=%zu k=%zu got=%d expect=%d", tag, n, k, got, ref[k]);
    check(got == ref[k], msg);
    /* 选择不应改变值集合（排序后 multiset 相同） */
    qsort(w, n, sizeof(int), cmp_int);
    check(memcmp(w, ref, n * sizeof(int)) == 0, "选择后值集合不变");
    free(ref); free(w);
}

static uint32_t lcg_state = 0x12345678u;
static int rnd_int(void) {
    lcg_state = lcg_state * 1103515245u + 12345u;
    return (int)((lcg_state >> 8) & 0xFFFFFFFFu) ^ 0x80000000;
}

int main(void) {
    setbuf(stdout, NULL);
    printf("== test_kth: algo=%s cap=%u ==\n", p2_kth_algo_name(), p2_kth_heap_cap());
    check(p2_kth_heap_cap() == 64, "heap cap 常量");

    /* 边界：n=1 与非法参数 */
    {
        int one[1] = { -7 };
        check(p2_kth_select(one, 1, 0) == -7, "n=1 k=0");
        int x[3] = {1, 2, 3};
        check(p2_kth_select(NULL, 3, 0) == 0, "NULL 返回 0");
        check(p2_kth_select(x, 0, 0) == 0, "n=0 返回 0");
        check(p2_kth_select(x, 3, 3) == 0, "k>=n 返回 0");
    }

    /* 题面头条数据：(i*37)%1000，n=2000（每个值出现两次）。
     * 0..4 各两次占据下标 0..9，故 sorted[9]=4（第 10 小，1-based），
     * sorted[10]=5（仓库约定 k=10，即“第十个”的 0-based 下标）。 */
    {
        enum { N = 2000 };
        static int data[N], ref[N];
        for (int i = 0; i < N; i++) data[i] = (i * 37) % 1000;
        memcpy(ref, data, sizeof data);
        qsort(ref, N, sizeof(int), cmp_int);
        check(ref[9] == 4 && ref[10] == 5, "头条参考值 sorted[9]=4 sorted[10]=5");
        check(p2_kth_select(data, N, 10) == 5, "头条 k=10 -> 5");
        check(p2_kth_select(data, N, 9) == 4, "头条 k=9（1-based 第十小）-> 4");
        check(p2_kth_select(data, N, 0) == ref[0], "k=0 最小值");
        check(p2_kth_select(data, N, N - 1) == ref[N - 1], "k=n-1 最大值");
    }

    /* 全相同 / 重复 / 极值边界 */
    {
        int eq[64]; for (int i = 0; i < 64; i++) eq[i] = 42;
        for (size_t k = 0; k < 64; k++) check(p2_kth_select(eq, 64, k) == 42, "全相同任意 k");
        int edge[8] = { INT_MIN, INT_MAX, 0, -1, 1, INT_MIN, INT_MAX, 0 };
        int er[8]; memcpy(er, edge, sizeof edge); qsort(er, 8, sizeof(int), cmp_int);
        for (size_t k = 0; k < 8; k++) expect_kth(edge, 8, k, "int 极值重复");
        (void)er;
        int dup[200]; for (int i = 0; i < 200; i++) dup[i] = i % 7 - 3;
        for (size_t k = 0; k < 200; k += 1) expect_kth(dup, 200, k, "dups7 全 k");
    }

    /* 多分布 × 多档规模 × 关键 k（含强制走基数路径的中间秩） */
    enum { NS = 6 };
    size_t sizes[NS] = { 2, 3, 16, 64, 100, 2000 };
    for (unsigned si = 0; si < NS; si++) {
        size_t n = sizes[si];
        int *a = (int *)malloc(n * sizeof(int));
        for (unsigned d = 0; d < 7; d++) {
            for (size_t i = 0; i < n; i++) {
                switch (d) {
                    case 0: a[i] = rnd_int(); break;                                  /* 全范围随机 */
                    case 1: a[i] = (int)((i * 37) % 1000); break;                     /* 仓库经典 */
                    case 2: a[i] = (int)i - (int)n / 2; break;                        /* 升序 */
                    case 3: a[i] = (int)n - (int)i; break;                            /* 降序 */
                    case 4: a[i] = 7; break;                                          /* 全相同 */
                    case 5: a[i] = (int)(i % 13); break;                              /* 窄基数重复 */
                    default: a[i] = (i & 1) ? INT_MIN : INT_MAX; break;              /* 两端极值 */
                }
            }
            size_t ks[] = {0, 1, 2, 9, 10, n / 2, n / 2 + 1, n - 3, n - 2, n - 1};
            for (unsigned ki = 0; ki < sizeof(ks) / sizeof(ks[0]); ki++) {
                size_t k = ks[ki];
                if (k >= n) continue;
                char tag[64]; snprintf(tag, sizeof tag, "dist%u", d);
                expect_kth(a, n, k, tag);
            }
        }
        free(a);
    }

    /* 大规格中间秩：堆窗口不覆盖，必须走基数路径且正确 */
    {
        enum { N = 20000 };
        int *a = (int *)malloc(N * sizeof(int));
        int *ref = (int *)malloc(N * sizeof(int));
        for (int i = 0; i < N; i++) a[i] = rnd_int();
        memcpy(ref, a, N * sizeof(int));
        qsort(ref, N, sizeof(int), cmp_int);
        size_t ks[] = { 64, 65, 100, 1000, N / 2, N - 65, N - 64 };
        for (unsigned i = 0; i < sizeof(ks) / sizeof(ks[0]); i++) {
            int *w = (int *)malloc(N * sizeof(int));
            memcpy(w, a, N * sizeof(int));
            int got = p2_kth_select(w, N, ks[i]);
            char msg[128]; snprintf(msg, sizeof msg, "radix-path n=%d k=%zu", N, ks[i]);
            check(got == ref[ks[i]], msg);
            free(w);
        }
        free(a); free(ref);
    }

    /* 整批 ABI：B 个不等长批次首尾相接 */
    {
        enum { B = 17 };
        size_t lens[B], ks[B], off[B];
        int payload[8192];
        size_t total = 0;
        int *refs[B];
        uint64_t ns[B];
        int out[B];
        for (int b = 0; b < B; b++) {
            lens[b] = 3 + (size_t)((b * 137) % 400);          /* 3..402 */
            ks[b] = (size_t)((b * 53) % lens[b]);
            off[b] = total;
            for (size_t i = 0; i < lens[b]; i++)
                payload[total + i] = (int)(((total * 31u + i * 17u) % 1000) - 500);
            total += lens[b];
            refs[b] = (int *)malloc(lens[b] * sizeof(int));
            memcpy(refs[b], payload + off[b], lens[b] * sizeof(int));
            qsort(refs[b], lens[b], sizeof(int), cmp_int);
        }
        int rc = p2_kth_batch(payload, total, off, lens, ks, B, out, ns);
        check(rc == 0, "batch 返回 0");
        for (int b = 0; b < B; b++) {
            char msg[128];
            snprintf(msg, sizeof msg, "batch b=%d n=%zu k=%zu", b, lens[b], ks[b]);
            check(out[b] == refs[b][ks[b]], msg);
            check(ns[b] > 0, "每批计时为正");
            free(refs[b]);
        }
        /* 不计时路径 */
        check(p2_kth_batch(payload, total, off, lens, ks, B, out, NULL) == 0, "ns=NULL 也成功");

        /* 错误参数 */
        check(p2_kth_batch(NULL, total, off, lens, ks, B, out, ns) == -1, "batch 空指针 -1");
        check(p2_kth_batch(payload, total, off, lens, ks, 0, out, ns) == -2, "batch B=0 -2");
        size_t bad_off[B], bad_len[B], bad_k[B];
        memcpy(bad_off, off, sizeof off); memcpy(bad_len, lens, sizeof lens); memcpy(bad_k, ks, sizeof ks);
        bad_off[0] = total + 1;
        check(p2_kth_batch(payload, total, bad_off, bad_len, bad_k, B, out, ns) == -3, "越界偏移 -3");
        memcpy(bad_off, off, sizeof off);
        bad_len[0] = 0;
        check(p2_kth_batch(payload, total, bad_off, bad_len, bad_k, B, out, ns) == -4, "len=0 -4");
        memcpy(bad_len, lens, sizeof lens);
        bad_k[0] = bad_len[0];
        check(p2_kth_batch(payload, total, bad_off, bad_len, bad_k, B, out, ns) == -4, "k>=len -4");
    }

    /* 旧基线仍在（加速比对照用），头条结果一致 */
    {
        int data[2000];
        for (int i = 0; i < 2000; i++) data[i] = (i * 37) % 1000;
        check(p1_kth_smallest(data, 2000, 10) == 5, "旧 p1_kth_smallest 头条仍是 5（基线未动）");
    }

    printf("test_kth fails=%d\n", fails);
    return fails ? 1 : 0;
}
