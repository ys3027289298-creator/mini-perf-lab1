/*
 * 稳定去重基准：六百万元素，多分布，多轮取最小值。
 * 同时逐项校验“无重复 / 顺序一致 / 无重复时等于输入 / 全相同只留一个”。
 * 退出码 0 表示五项全部成立。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <time.h>
#include "perf1.h"
#include "dedup_fast.h"

#define N 6000000
#define REPS 15
#define LIMIT_MS 31.0

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e3 + ts.tv_nsec / 1e6;
}

static uint64_t rng = 0x9E3779B97F4A7C15ull;
static uint64_t xrand(void) { rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17; return rng; }

static void fill(int *a, size_t n, int kind) {
    for (size_t i = 0; i < n; i++) {
        switch (kind) {
        case 0: a[i] = (int)(uint32_t)xrand(); break;                       /* 全随机，基本无重复 */
        case 1: a[i] = (int)(xrand() % 1000); break;                        /* 大量重复 */
        case 2: a[i] = 0; break;                                            /* 全部相同 */
        case 3: a[i] = (int)i; break;                                       /* 无重复 */
        case 4: a[i] = (int)i; break;                                       /* 一对重复 */
        case 5: a[i] = (int)((xrand() % 2) ? 42 : (int)(uint32_t)xrand()); break; /* 一半相同 */
        case 6: a[i] = (i < n / 2) ? (int)(xrand() % 16) : (int)(uint32_t)xrand(); break; /* 重复集中开头 */
        }
    }
    if (kind == 4 && n > 1) a[n / 2] = a[n / 2 + 1];
}

/* 无重复 + 是输入的子序列 */
static int check_result(const int *a, size_t n, const int *out, size_t m, const char *tag) {
    int ok = 1;
    /* 子序列 */
    size_t p = 0;
    for (size_t i = 0; i < n && p < m; i++) if (a[i] == out[p]) p++;
    if (p != m) { printf("  [%s] 顺序不一致（不是子序列）\n", tag); ok = 0; }
    /* 无重复：用哈希集合 */
    size_t cap = 16; while (cap < m * 2 + 8) cap <<= 1;
    uint32_t *tab = (uint32_t *)malloc(cap * 4);
    unsigned char *used = (unsigned char *)calloc(cap, 1);
    if (!tab || !used) { free(tab); free(used); printf("  [%s] 判重分配失败\n", tag); return 0; }
    size_t mask = cap - 1;
    for (size_t i = 0; i < m && ok; i++) {
        uint32_t k = (uint32_t)out[i];
        uint32_t z = k + 0x9e3779b9u;
        z ^= z >> 16; z *= 0x85ebca6bu; z ^= z >> 13; z *= 0xc2b2ae35u; z ^= z >> 16;
        size_t h = z & mask;
        while (used[h] && tab[h] != k) h = (h + 1) & mask;
        if (used[h]) { printf("  [%s] 输出有重复值\n", tag); ok = 0; }
        else { used[h] = 1; tab[h] = k; }
    }
    free(tab); free(used);
    return ok;
}

int main(void) {
    setbuf(stdout, NULL);
    int *a = (int *)malloc(N * sizeof(int));
    int *out = (int *)malloc(N * sizeof(int));
    if (!a || !out) { printf("分配失败\n"); return 1; }

    static const char *names[] = {"全随机", "大量重复", "全部相同", "无重复", "一对重复", "一半相同", "开头集中重复"};
    int all_ok = 1;
    double overall_worst = 0;

    printf("n = %d, 每档 %d 轮取最小值，上限 %.0f ms\n", N, REPS, LIMIT_MS);
    for (int kind = 0; kind < 7; kind++) {
        fill(a, N, kind);
        size_t m = 0;
        double best = 1e9;
        for (int r = 0; r < REPS; r++) {
            double t0 = now_ms();
            m = p1_dedup_stable_fast(a, N, out);
            double t = now_ms() - t0;
            if (t < best) best = t;
        }
        int ok = check_result(a, N, out, m, names[kind]);

        /* 专项断言 */
        if (kind == 3) {   /* 无重复：输出等于输入 */
            if (m != N || memcmp(a, out, N * sizeof(int)) != 0) {
                printf("  [无重复] 输出不等于输入\n"); ok = 0;
            }
        }
        if (kind == 2) {   /* 全部相同：只留一个 */
            if (m != 1 || out[0] != 0) { printf("  [全部相同] 未只留一个\n"); ok = 0; }
        }
        if (kind == 4) {   /* 一对重复：数量少一、顺序不变 */
            if (m != N - 1) { printf("  [一对重复] 数量不对 m=%zu\n", m); ok = 0; }
            size_t k = 0, second = N / 2 + 1;
            for (size_t i = 0; i < N && ok; i++) {
                if (i == second) continue;  /* 第二次出现的那个被去掉 */
                if (k >= m || out[k] != a[i]) { printf("  [一对重复] 顺序变了\n"); ok = 0; break; }
                k++;
            }
        }
        int within = best <= LIMIT_MS;
        if (best > overall_worst) overall_worst = best;
        printf("  %-12s m=%7zu  最小 %6.2f ms  %s  %s\n",
               names[kind], m, best, within ? "达标" : "超时", ok ? "正确" : "错误");
        if (!ok || !within) all_ok = 0;
    }

    printf("最慢一档 %.2f ms（上限 %.0f ms）\n", overall_worst, LIMIT_MS);
    printf(all_ok ? "五项验收：PASS\n" : "五项验收：FAIL\n");
    free(a); free(out);
    return all_ok ? 0 : 1;
}
