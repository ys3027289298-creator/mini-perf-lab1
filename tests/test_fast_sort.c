/* -*- coding: utf-8 -*-
 * test_fast_sort.c —— p1_fast_sort 高速基数内核的正确性自检。
 *
 * 所有用例都与 glibc qsort（升序）逐字节 memcmp 对拍，覆盖：
 *   - n=0..40 多组确定性序列（含重复、负数、边界）；
 *   - 验收四点规模 2k/20k/200k/1M × 8 种分布；
 *   - INT_MIN/INT_MAX 边界值；
 *   - 全相同输入排序后与原数组逐个相等（门 2）；
 *   - p1_sort_radix_buf 调用方供缓冲路径；
 *   - p1_sort_msd_inplace 与 p1_fast_sort 超过静态池容量(1,000,000) 的降级路径。
 * 退出码非 0 表示有失败（Makefile test 目标直接依赖）。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include "p1_fast_sort.h"

static int g_fails = 0;

static int cmp_int(const void *a, const void *b) {
    int x = *(const int *)a, y = *(const int *)b;
    return (x > y) - (x < y);
}

static unsigned g_rs = 0x9e3779b9u;
static unsigned xr(void) {
    unsigned x = g_rs;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    g_rs = x;
    return x;
}

/* 生成第 pat 种分布到 out（调用方保证 n 容量）。 */
static void fill(int *out, size_t n, int pat) {
    switch (pat) {
    case 0: /* 仓库经典 (i*37)%1000 */
        for (size_t i = 0; i < n; i++) out[i] = (int)((i * 37u) % 1000u);
        break;
    case 1: /* 全范围随机 int32 */
        for (size_t i = 0; i < n; i++) {
            uint32_t u = (xr() << 1) ^ (xr() >> 15);
            out[i] = (int)u;
        }
        break;
    case 2: /* rand ±50 万 */
        for (size_t i = 0; i < n; i++) out[i] = (int)(xr() % 1000001u) - 500000;
        break;
    case 3: /* 全相同 */
        for (size_t i = 0; i < n; i++) out[i] = 20261211;
        break;
    case 4: /* 逆序 */
        for (size_t i = 0; i < n; i++) out[i] = (int)(n - i);
        break;
    case 5: /* 窄基数 0..3 */
        for (size_t i = 0; i < n; i++) out[i] = (int)(xr() % 4u);
        break;
    case 6: /* lab ±50 */
        for (size_t i = 0; i < n; i++) out[i] = (int)(((i * 37u) % 100u) - 50u);
        break;
    default: /* 已升序（含负数起步） */
        for (size_t i = 0; i < n; i++) out[i] = (int)i - 500000;
        break;
    }
}

static const char *PAT_NAMES[8] = {
    "canonical_i37%1000", "rand32", "rand+-500k", "same",
    "reverse", "narrow_0..3", "lab_pm50", "sorted_shift"
};

/* 对 work 排序并与 ref(qsort 副本) memcmp；失败计 g_fails。 */
static void check_against_qsort(const char *tag, const int *master,
                                int *work, int *ref, size_t n,
                                void (*sortfn)(int *, size_t)) {
    memcpy(work, master, n * sizeof(int));
    memcpy(ref, master, n * sizeof(int));
    qsort(ref, n, sizeof(int), cmp_int);
    sortfn(work, n);
    if (memcmp(work, ref, n * sizeof(int)) != 0) {
        printf("  FAIL %s n=%zu：与 qsort 结果不一致\n", tag, n);
        for (size_t i = 0; i < n && i < 16; i++)
            if (work[i] != ref[i]) {
                printf("    首个差异 @%zu: got %d expect %d\n", i, work[i], ref[i]);
                break;
            }
        g_fails++;
    }
}

static void sort_fast_wrap(int *a, size_t n) { p1_fast_sort(a, n); }
static void sort_msd_wrap(int *a, size_t n) { p1_sort_msd_inplace(a, n); }

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    const char *name = p1_sort_engine_name();
    if (!name || !strstr(name, "radix")) {
        printf("  FAIL engine_name=%s\n", name ? name : "(null)");
        g_fails++;
    } else {
        printf("engine=%s\n", name);
    }

    /* 1) 小序列：n=0..48 × 8 分布（n=0/1 时 qsort 也安全）。 */
    for (size_t n = 0; n <= 48; n++) {
        int master[64], work[64], ref[64];
        for (int pat = 0; pat < 8; pat++) {
            fill(master, n, pat);
            check_against_qsort("small", master, work, ref, n, sort_fast_wrap);
        }
    }
    printf("小序列 n=0..48 × 8 分布对拍完成\n");

    /* 2) 边界值专项：INT_MIN / INT_MAX / -1 / 0 混合与全边界。 */
    {
        enum { BN = 257 };
        int master[BN], work[BN], ref[BN];
        int edges[] = {0, 1, -1, 2, -2, 127, -128, 255, -256,
                       32767, -32768, 65535, -65536,
                       0x7fffffff, (int)0x80000000u};
        for (size_t i = 0; i < BN; i++)
            master[i] = edges[i % (sizeof(edges) / sizeof(edges[0]))];
        check_against_qsort("edges", master, work, ref, BN, sort_fast_wrap);

        size_t ne = sizeof(edges) / sizeof(edges[0]);
        for (size_t ei = 0; ei < ne; ei++) {
            int v = edges[ei];
            for (size_t n = 2; n <= 300; n += 97) {
                int *m = (int *)malloc(n * sizeof(int));
                int *w = (int *)malloc(n * sizeof(int));
                int *r = (int *)malloc(n * sizeof(int));
                if (!m || !w || !r) { printf("分配失败\n"); return 2; }
                for (size_t i = 0; i < n; i++) m[i] = v;
                /* 门 2：全相同恒等（排序后字节级不变）。 */
                memcpy(w, m, n * sizeof(int));
                p1_fast_sort(w, n);
                if (memcmp(w, m, n * sizeof(int)) != 0) {
                    printf("  FAIL 全相同恒等 v=%d n=%zu\n", v, n);
                    g_fails++;
                }
                free(m); free(w); free(r);
            }
        }
        printf("INT 边界 + 全相同恒等专项完成\n");
    }

    /* 3) 验收四点规模 × 8 分布（1M 只跑 4 种重分布以控制时长）。 */
    static const size_t points[] = {2000, 20000, 200000, 1000000};
    for (size_t pi = 0; pi < sizeof(points) / sizeof(points[0]); pi++) {
        size_t n = points[pi];
        int *master = (int *)malloc(n * sizeof(int));
        int *work = (int *)malloc(n * sizeof(int));
        int *ref = (int *)malloc(n * sizeof(int));
        int *buf = (int *)malloc(n * sizeof(int));
        if (!master || !work || !ref || !buf) { printf("分配失败\n"); return 2; }
        int pats = (n >= 1000000) ? 4 : 8;
        for (int pat = 0; pat < pats; pat++) {
            fill(master, n, pat);
            check_against_qsort(PAT_NAMES[pat], master, work, ref, n,
                                 sort_fast_wrap);

            /* 调用方供缓冲路径也对拍一次。 */
            memcpy(work, master, n * sizeof(int));
            p1_sort_radix_buf(work, n, buf);
            if (memcmp(work, ref, n * sizeof(int)) != 0) {
                printf("  FAIL radix_buf n=%zu pat=%d\n", n, pat);
                g_fails++;
            }
        }
        printf("四点 n=%-8zu × %d 分布（fast + 外部 buf）对拍完成\n", n, pats);
        free(master); free(work); free(ref); free(buf);
    }

    /* 4) MSD 原地降级路径：普通规模 + 超过静态池容量 1,000,000。 */
    {
        size_t ns[] = {200000, 1000005};
        for (size_t k = 0; k < sizeof(ns) / sizeof(ns[0]); k++) {
            size_t n = ns[k];
            int *master = (int *)malloc(n * sizeof(int));
            int *work = (int *)malloc(n * sizeof(int));
            int *ref = (int *)malloc(n * sizeof(int));
            if (!master || !work || !ref) { printf("分配失败\n"); return 2; }
            fill(master, n, (int)k); /* canonical 与 rand32 各一 */
            check_against_qsort("msd", master, work, ref, n, sort_msd_wrap);
            /* p1_fast_sort 在 n>POOL_CAP 时内部应走同一条 MSD 降级。 */
            check_against_qsort("fast-over-pool", master, work, ref, n,
                                sort_fast_wrap);
            printf("MSD/超池降级 n=%zu 对拍完成\n", n);
            free(master); free(work); free(ref);
        }
    }

    printf("test_fast_sort fails=%d\n", g_fails);
    return g_fails ? 1 : 0;
}
