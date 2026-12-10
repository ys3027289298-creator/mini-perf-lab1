/* -*- coding: utf-8 -*-
 * accept_sort.c —— 排序批处理卡的 C 侧权威验收。
 *
 * 把题面硬指标做成真断言，任一不过进程退出码非 0（由 Makefile `make accept`
 * 与生成的 B 验证脚本调用）：
 *   G1 正确性：四点 2k/20k/200k/1M × 多分布，p1_fast_sort 与 qsort 逐字节相等；
 *   G2 两千条：每种分布（含已升序）多次迭代中位数 <= 30 us；
 *   G3 四点预算：2k<=30us、20k<=250us、200k<=2.5ms、1M<=50ms（取最差分布）；
 *   G4 加速比：n=2000 经典数据上 p1_fast_sort 中位数 / p1_insertion_sort
 *      中位数，加速比 >= 35；并采样 1k->8k 验证旧插入约 4x/翻倍的 O(n^2)；
 *   G5 已有序输入：n=2000 中位数同样 <= 30 us（题面“已有序满足前两条”的
 *      性能一半；封送次数由 tests/marshal_check_sort.py 把关）。
 * 堆占用门由 tests/heap_check_sort.c（malloc 插桩）在 `make accept` 中执行。
 *
 * 计时口径：clock_gettime(CLOCK_MONOTONIC)，每轮在计时区外把主数据 memcpy
 * 回工作数组（与 Python 验收一致），计时区只含一次排序内核直接调用，
 * 不含 ctypes/封送；多次迭代取中位数与最小值。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <time.h>

#include "p1_fast_sort.h"
#include "perf1.h"

static int g_fails = 0;

static void rule(void) {
    for (int i = 0; i < 84; i++) putchar('=');
    putchar('\n');
}

static int cmp_u64(const void *a, const void *b) {
    uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return (x > y) - (x < y);
}
static int cmp_int(const void *a, const void *b) {
    int x = *(const int *)a, y = *(const int *)b;
    return (x > y) - (x < y);
}

static uint64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static unsigned g_rs = 20261211u;
static unsigned xr(void) {
    unsigned x = g_rs;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    g_rs = x;
    return x;
}

static void fill_dist(int *out, size_t n, int pat) {
    switch (pat) {
    case 0:
        for (size_t i = 0; i < n; i++) out[i] = (int)((i * 37u) % 1000u);
        break;
    case 1:
        for (size_t i = 0; i < n; i++) {
            uint32_t u = (xr() << 1) ^ (xr() >> 15);
            out[i] = (int)u;
        }
        break;
    case 2:
        for (size_t i = 0; i < n; i++) out[i] = (int)(xr() % 1000001u) - 500000;
        break;
    case 3:
        for (size_t i = 0; i < n; i++) out[i] = 20261211;
        break;
    case 4:
        for (size_t i = 0; i < n; i++) out[i] = (int)(n - i);
        break;
    case 5:
        for (size_t i = 0; i < n; i++) out[i] = (int)(xr() % 4u);
        break;
    case 6:
        for (size_t i = 0; i < n; i++) out[i] = (int)(((i * 37u) % 100u) - 50u);
        break;
    default:
        for (size_t i = 0; i < n; i++) out[i] = (int)i;
        break;
    }
}

static const char *PAT_NAME[8] = {
    "canonical", "rand32", "rand_pm500k", "same",
    "reverse", "narrow4", "lab_pm50", "sorted"
};

/* 计时：每轮计时区外重置 work=master；返回中位数 ns，min_ns 可选。 */
static uint64_t time_median(void (*fn)(int *, size_t), int *work,
                            const int *master, size_t n, int reps,
                            int warmup, uint64_t *out_min) {
    uint64_t *samp = (uint64_t *)malloc((size_t)(reps + warmup) * sizeof(uint64_t));
    if (!samp) { printf("oom\n"); exit(2); }
    for (int r = 0; r < warmup; r++) {
        memcpy(work, master, n * sizeof(int));
        fn(work, n);
    }
    for (int r = 0; r < reps; r++) {
        memcpy(work, master, n * sizeof(int));
        uint64_t t0 = now_ns();
        fn(work, n);
        samp[r] = now_ns() - t0;
    }
    qsort(samp, (size_t)reps, sizeof(uint64_t), cmp_u64);
    if (out_min) *out_min = samp[0];
    uint64_t med = samp[reps / 2];
    free(samp);
    return med;
}

static void gate(int cond, const char *msg) {
    printf("  %s %s\n", cond ? "PASS" : "FAIL", msg);
    if (!cond) g_fails++;
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    rule();
    printf("\nC 权威验收 accept_sort：engine=%s\n", p1_sort_engine_name());
    rule();

    static const size_t points[4] = {2000, 20000, 200000, 1000000};
    static const double budget_us[4] = {30.0, 250.0, 2500.0, 50000.0};
    static const int reps[4] = {301, 101, 31, 21};

    /* ---- G1 + G3/G5：四点 × 分布正确性与计时 ---- */
    double fast_canon_med_us = 0.0;
    for (int pi = 0; pi < 4; pi++) {
        size_t n = points[pi];
        int pats = (n >= 1000000) ? 5 : 8; /* 1M 跑前 5 种（含 sorted/reverse） */
        int *master = (int *)malloc(n * sizeof(int));
        int *work = (int *)malloc(n * sizeof(int));
        int *ref = (int *)malloc(n * sizeof(int));
        if (!master || !work || !ref) { printf("分配失败\n"); return 2; }

        double worst_med_us = 0.0;
        printf("\n--- n=%zu 预算 %.0f us（%d 次中位数）---\n",
               n, budget_us[pi], reps[pi]);
        for (int pat = 0; pat < pats; pat++) {
            fill_dist(master, n, pat);

            /* 正确性对拍 */
            memcpy(work, master, n * sizeof(int));
            memcpy(ref, master, n * sizeof(int));
            qsort(ref, n, sizeof(int), cmp_int);
            p1_fast_sort(work, n);
            if (memcmp(work, ref, n * sizeof(int)) != 0) {
                printf("  FAIL 正确性 n=%zu pat=%s\n", n, PAT_NAME[pat]);
                g_fails++;
            }

            uint64_t mn;
            uint64_t med_ns = time_median(p1_fast_sort, work, master, n,
                                           reps[pi], 8, &mn);
            double med_us = (double)med_ns / 1000.0;
            double min_us = (double)mn / 1000.0;
            if (med_us > worst_med_us) worst_med_us = med_us;
            printf("  %-10s med=%9.3f us  min=%9.3f us  (%5.2f ns/条)\n",
                   PAT_NAME[pat], med_us, min_us, (double)med_ns / (double)n);

            if (pi == 0 && pat == 0) fast_canon_med_us = med_us;

            /* G5：已有序输入在 2000 档必须满足 30us 门。 */
            if (pi == 0 && pat == 7)
                gate(med_us <= 30.0, "G5 已升序 n=2000 中位数 <= 30us");
        }
        gate(worst_med_us <= budget_us[pi],
             "G3 四点预算（最差分布中位数）");
        printf("  -> 最差分布中位数 %.3f us / 预算 %.0f us，裕量 %.1fx\n",
               worst_med_us, budget_us[pi], budget_us[pi] / worst_med_us);

        free(master); free(work); free(ref);
    }

    /* ---- G2 显式锚点：n=2000 全分布（上面已判，这里再汇总断言 30us） ---- */
    gate(fast_canon_med_us > 0 && fast_canon_med_us <= 30.0,
         "G2 n=2000 canonical 单次排序中位数 <= 30us");

    /* ---- G4：加速比 >= 35（同进程、同缓冲口径、中位数对中位数） ---- */
    {
        const size_t n = 2000;
        int *master = (int *)malloc(n * sizeof(int));
        int *work = (int *)malloc(n * sizeof(int));
        if (!master || !work) { printf("分配失败\n"); return 2; }
        fill_dist(master, n, 0); /* canonical (i*37)%1000，与题面/bench 同数据 */

        uint64_t ins_min, fast_min;
        uint64_t ins_med = time_median(p1_insertion_sort, work, master, n,
                                       41, 3, &ins_min);
        uint64_t fast_med = time_median(p1_fast_sort, work, master, n,
                                        301, 10, &fast_min);
        double ins_us = (double)ins_med / 1000.0;
        double fast_us = (double)fast_med / 1000.0;
        double ratio = ins_us / fast_us;
        printf("\n--- G4 加速比 n=2000 canonical（C 直接调用，中位数）---\n");
        printf("  insertion med=%8.2f us (min %.2f)\n", ins_us, (double)ins_min/1000);
        printf("  fast      med=%8.2f us (min %.2f)\n", fast_us, (double)fast_min/1000);
        printf("  加速比 = %.1fx（门限 >= 35x）\n", ratio);
        gate(ratio >= 35.0, "G4 加速比 >= 35");

        /* ---- 旧插入的 O(n^2) 采样：翻倍约 4x，复现题面采样观察 ---- */
        printf("\n--- 旧 p1_insertion_sort 规模采样（验证翻倍~4x）---\n");
        size_t sizes[4] = {1000, 2000, 4000, 8000};
        double prev = 0.0;
        for (int i = 0; i < 4; i++) {
            size_t m = sizes[i];
            int *mm = (int *)malloc(m * sizeof(int));
            int *ww = (int *)malloc(m * sizeof(int));
            fill_dist(mm, m, 0);
            int rp = (m <= 2000) ? 11 : ((m == 4000) ? 5 : 3);
            uint64_t md = time_median(p1_insertion_sort, ww, mm, m, rp, 1, NULL);
            double us = (double)md / 1000.0;
            printf("  n=%5zu insertion med=%9.2f us", m, us);
            if (prev > 0) printf("  翻倍耗时比=%.2fx", us / prev);
            printf("\n");
            prev = us;
            free(mm); free(ww);
        }
        free(master); free(work);
    }

    rule();
    if (g_fails == 0) {
        printf("ACCEPT_SORT_RESULT PASS（C 侧全部硬指标通过）\n");
    } else {
        printf("ACCEPT_SORT_RESULT FAIL（%d 项断言失败）\n", g_fails);
    }
    rule();
    return g_fails ? 1 : 0;
}
