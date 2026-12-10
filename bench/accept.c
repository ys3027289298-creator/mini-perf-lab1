/*
 * accept.c —— mini-perf-lab1 / perf lab 2 的五条硬指标验收（权威 C 口径）。
 *
 * 门 1：输出必须升序，且与 qsort 参考结果逐元素相等（多分布 × 两档规模）。
 * 门 2：全相同输入，排序结果与原输入逐个（字节级）相等（4100 / 380000）。
 * 门 3：n=4100，中位数摊到每条 <= 10 ns（整批 <= 41 us）。
 * 门 4：n=380000，中位数摊到每条 <= 10 ns（整批 <= 3.8 ms）。
 * 门 5：p1_fast_sort 排序相位内的堆峰值 <= 1 MiB（用 malloc 插桩实测；
 *       主路径使用 BSS 静态复用池，排序自身 0 次堆分配）。
 *
 * 计时只包 p1_fast_sort 调用；每次迭代前在计时区外重新拷贝主数据，
 * 时间用 CLOCK_MONOTONIC_RAW 纳秒；统计取中位数与最小值。
 *
 * 构建（见 Makefile 的 accept 目标）：
 *   gcc -O3 -march=native -fno-strict-aliasing -std=c11 -Iinclude \
 *       bench/accept.c src/p1_fast.c -ldl -o build/accept/accept
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <time.h>
#include <dlfcn.h>
#include "p1_fast.h"

#define GATE_NS_PER_ELEM 10.0
#define GATE_HEAP_BYTES  (1024u * 1024u)   /* 一兆 = 1 MiB */

/* ---------------- 堆插桩：统计排序相位内的存活堆增量 ---------------- */

static void *(*real_malloc)(size_t) = NULL;
static void *(*real_calloc)(size_t, size_t) = NULL;
static void *(*real_realloc)(void *, size_t) = NULL;
static void (*real_free)(void *) = NULL;

#define HB_MAX 16384
static void  *hb_ptr[HB_MAX];
static size_t hb_sz[HB_MAX];
static int    hb_n = 0;
static long   hb_live = 0;          /* 当前被跟踪的存活字节 */
static long   hb_global_peak = 0;

static int    hb_phase_on = 0;
static long   hb_phase_base = 0;
static long   hb_phase_peak = 0;
static long   hb_phase_allocs = 0;

static void __attribute__((constructor)) hb_init(void) {
    real_malloc = dlsym(RTLD_NEXT, "malloc");
    real_calloc = dlsym(RTLD_NEXT, "calloc");
    real_realloc = dlsym(RTLD_NEXT, "realloc");
    real_free = dlsym(RTLD_NEXT, "free");
}

static void hb_record(void *p, size_t n) {
    if (p && hb_n < HB_MAX) {
        hb_ptr[hb_n] = p;
        hb_sz[hb_n] = n;
        hb_n++;
    }
    hb_live += (long)n;
    if (hb_live > hb_global_peak) hb_global_peak = hb_live;
    if (hb_phase_on) {
        hb_phase_allocs++;
        long delta = hb_live - hb_phase_base;
        if (delta > hb_phase_peak) hb_phase_peak = delta;
    }
}

void *malloc(size_t n) {
    if (!real_malloc) hb_init();
    void *p = real_malloc ? real_malloc(n) : NULL;
    if (p) hb_record(p, n);
    return p;
}

void *calloc(size_t c, size_t k) {
    if (!real_calloc) hb_init();
    size_t n = c * k;
    void *p = real_calloc ? real_calloc(c, k) : NULL;
    if (p) { memset(p, 0, n); hb_record(p, n); }
    return p;
}

void *realloc(void *p, size_t n) {
    if (!real_realloc) hb_init();
    if (!p) { void *q = real_realloc ? real_realloc(NULL, n) : NULL; if (q) hb_record(q, n); return q; }
    /* 从表里移除旧块 */
    for (int i = 0; i < hb_n; i++) {
        if (hb_ptr[i] == p) {
            hb_live -= (long)hb_sz[i];
            hb_ptr[i] = hb_ptr[hb_n - 1];
            hb_sz[i] = hb_sz[hb_n - 1];
            hb_n--;
            break;
        }
    }
    void *q = real_realloc ? real_realloc(p, n) : NULL;
    if (q) hb_record(q, n);
    return q;
}

void free(void *p) {
    if (!p) return;
    if (!real_free) hb_init();
    for (int i = 0; i < hb_n; i++) {
        if (hb_ptr[i] == p) {
            hb_live -= (long)hb_sz[i];
            hb_ptr[i] = hb_ptr[hb_n - 1];
            hb_sz[i] = hb_sz[hb_n - 1];
            hb_n--;
            break;
        }
    }
    if (real_free) real_free(p);
}

static void heap_phase_begin(void) {
    hb_phase_on = 1;
    hb_phase_base = hb_live;
    hb_phase_peak = 0;
    hb_phase_allocs = 0;
}
static long heap_phase_peak(void) { return hb_phase_peak; }
static long heap_phase_allocs(void) { return hb_phase_allocs; }
static void heap_phase_end(void) { hb_phase_on = 0; }

/* ---------------- 计时与数据 ---------------- */

static uint64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC_RAW, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

static unsigned g_rng = 0x9e3779b9u;
static unsigned xr(void) {
    unsigned x = g_rng;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    g_rng = x;
    return x;
}

enum { PAT_RAND32 = 0, PAT_LAB37, PAT_RANDWIDE, PAT_EQUAL, PAT_REVERSE,
       PAT_LOWCARD, PAT_TEST50, PAT_RAND100K, PAT_N };
static const char *PAT_NAME[PAT_N] = {
    "rand32全范围", "lab_i37%1000", "rand±50万", "全相同",
    "完全逆序", "rand0..3", "lab_±50", "rand0..10万"
};

static void gen(int pat, int *a, size_t n) {
    g_rng = 0x9e3779b9u ^ (unsigned)pat * 0x85ebca6bu;
    for (size_t i = 0; i < n; i++) {
        switch (pat) {
        case PAT_RAND32:   a[i] = (int)xr(); break;
        case PAT_LAB37:    a[i] = (int)((i * 37u) % 1000u); break;
        case PAT_RANDWIDE: a[i] = (int)(xr() % 1000000u) - 500000; break;
        case PAT_EQUAL:    a[i] = 20261211; break;
        case PAT_REVERSE:  a[i] = (int)(n - i); break;
        case PAT_LOWCARD:  a[i] = (int)(xr() % 4u); break;
        case PAT_TEST50:   a[i] = (int)((i * 37u) % 100u) - 50; break;
        case PAT_RAND100K: a[i] = (int)(xr() % 100000u); break;
        }
    }
}

static int cmp_int(const void *x, const void *y) {
    int a = *(const int *)x, b = *(const int *)y;
    return (a > b) - (a < b);
}

static int is_ascending(const int *a, size_t n) {
    for (size_t i = 1; i < n; i++)
        if (a[i - 1] > a[i]) return 0;
    return 1;
}

static int cmp_u64(const void *x, const void *y) {
    uint64_t a = *(const uint64_t *)x, b = *(const uint64_t *)y;
    return (a > b) - (a < b);
}

/* 返回中位数 ns；*out_min 为最小值；调用前 work 内容任意，master 为基准。 */
static uint64_t time_sort(const int *master, int *work, size_t n,
                          int warmup, int reps, uint64_t *out_min) {
    for (int w = 0; w < warmup; w++) {
        memcpy(work, master, n * sizeof(int));
        p1_fast_sort(work, n);
    }
    uint64_t *ts = malloc((size_t)reps * sizeof(uint64_t));
    if (!ts) { printf("OOM\n"); exit(2); }
    for (int r = 0; r < reps; r++) {
        memcpy(work, master, n * sizeof(int));
        uint64_t t0 = now_ns();
        p1_fast_sort(work, n);
        ts[r] = now_ns() - t0;
    }
    qsort(ts, (size_t)reps, sizeof(uint64_t), cmp_u64);
    *out_min = ts[0];
    uint64_t med = ts[reps / 2];
    free(ts);
    return med;
}

int main(void) {
    setbuf(stdout, NULL);
    int fails = 0;
    int gate1_ok = 1, gate2_ok = 1, gate3_ok = 1, gate4_ok = 1, gate5_ok = 1;

    printf("======================================================================\n");
    printf(" perf lab 2 五条硬指标验收  (gcc %s, 构建见 Makefile accept)\n",
           __VERSION__);
    FILE *cpu = fopen("/proc/cpuinfo", "r");
    if (cpu) {
        char line[512];
        while (fgets(line, sizeof line, cpu)) {
            if (strncmp(line, "model name", 10) == 0) {
                char *colon = strchr(line, ':');
                if (colon) printf(" CPU:%s", colon + 1);
                break;
            }
        }
        fclose(cpu);
    }
    printf(" 计时: CLOCK_MONOTONIC_RAW, 中位数/最小值, 单位 ns/条\n");
    printf("======================================================================\n");

    /* ---------- 门 1 + 门 3/4：两档规模 × 8 种分布 ---------- */
    struct SizeCase { size_t n; int reps; int warmup; double budget_us; };
    struct SizeCase cases[2] = {
        { 4100u,   300, 10, 41.0 },   /* 10 ns/条 * 4100 */
        { 380000u, 60,  5, 3800.0 },  /* 10 ns/条 * 380000 */
    };

    for (int ci = 0; ci < 2; ci++) {
        size_t n = cases[ci].n;
        int reps = cases[ci].reps, warmup = cases[ci].warmup;
        int *master = malloc(n * sizeof(int));
        int *work   = malloc(n * sizeof(int));
        int *ref    = malloc(n * sizeof(int));
        if (!master || !work || !ref) { printf("OOM\n"); return 2; }

        printf("\n--- n=%zu （整批门限 %.0f us = %.0f ns/条；%d 次取中位数）---\n",
               n, cases[ci].budget_us, GATE_NS_PER_ELEM, reps);
        printf("  %-14s %12s %12s %10s  %s\n",
               "分布", "中位us", "最小us", "中位ns/条", "判定/正确性");

        double worst_med_ns_per_elem = 0.0;
        for (int pat = 0; pat < PAT_N; pat++) {
            gen(pat, master, n);
            memcpy(ref, master, n * sizeof(int));
            qsort(ref, n, sizeof(int), cmp_int);

            /* 正确性（门 1）：单独一次排序后与 qsort 逐元素相等 */
            memcpy(work, master, n * sizeof(int));
            p1_fast_sort(work, n);
            int correct = is_ascending(work, n) &&
                          memcmp(work, ref, n * sizeof(int)) == 0;
            if (!correct) {
                gate1_ok = 0; fails++;
                printf("  %-14s 正确性 FAIL\n", PAT_NAME[pat]);
                continue;
            }

            uint64_t mn;
            uint64_t med = time_sort(master, work, n, warmup, reps, &mn);
            double med_e = (double)med / (double)n;
            double min_e = (double)mn / (double)n;
            if (med_e > worst_med_ns_per_elem) worst_med_ns_per_elem = med_e;
            int perf_ok = med_e <= GATE_NS_PER_ELEM;
            if (ci == 0 && !perf_ok) gate3_ok = 0;
            if (ci == 1 && !perf_ok) gate4_ok = 0;
            if (!perf_ok) fails++;

            printf("  %-14s %12.3f %12.3f %10.2f  %s (min %.2f)\n",
                   PAT_NAME[pat], med / 1000.0, mn / 1000.0, med_e,
                   perf_ok ? "✓" : "✗超门", min_e);
        }
        printf("  => 最差分布中位数 %.2f ns/条（门限 %.0f）：%s\n",
               worst_med_ns_per_elem, GATE_NS_PER_ELEM,
               worst_med_ns_per_elem <= GATE_NS_PER_ELEM ? "PASS" : "FAIL");
        if (ci == 0 && worst_med_ns_per_elem > GATE_NS_PER_ELEM) gate3_ok = 0;
        if (ci == 1 && worst_med_ns_per_elem > GATE_NS_PER_ELEM) gate4_ok = 0;

        free(master); free(work); free(ref);
    }

    /* ---------- 门 2：全相同输入，输出与原输入逐个相等 ---------- */
    printf("\n--- 门 2：全相同输入字节级恒等 ---\n");
    {
        size_t ns[2] = {4100, 380000};
        int vals[4] = {0, 7, -1, 0x7fffffff};
        for (int i = 0; i < 2; i++) {
            size_t n = ns[i];
            int *orig = malloc(n * sizeof(int));
            int *work = malloc(n * sizeof(int));
            if (!orig || !work) { printf("OOM\n"); return 2; }
            for (size_t v = 0; v < 4; v++) {
                for (size_t j = 0; j < n; j++) { orig[j] = vals[v]; work[j] = vals[v]; }
                p1_fast_sort(work, n);
                if (memcmp(work, orig, n * sizeof(int)) != 0) {
                    gate2_ok = 0; fails++;
                    printf("  n=%zu val=%d: 输出与原输入不一致 FAIL\n", n, vals[v]);
                }
            }
            printf("  n=%zu 全相同（4 种值）memcmp 原输入：%s\n", n,
                   gate2_ok ? "PASS" : "FAIL");
            free(orig); free(work);
        }
    }

    /* ---------- 门 5：堆峰值插桩（排序相位内） ---------- */
    printf("\n--- 门 5：堆峰值（malloc 插桩，仅计排序相位内增量）---\n");
    {
        size_t n = 380000;
        int *master = malloc(n * sizeof(int));
        int *work   = malloc(n * sizeof(int));
        int *extbuf = malloc(n * sizeof(int));   /* 调用方常驻工作区，相位外分配 */
        if (!master || !work || !extbuf) { printf("OOM\n"); return 2; }
        gen(PAT_RAND32, master, n);

        /* 规范入口 p1_fast_sort：静态池路径，相位内不应有任何堆动作 */
        heap_phase_begin();
        for (int r = 0; r < 10; r++) {
            memcpy(work, master, n * sizeof(int));
            p1_fast_sort(work, n);
        }
        long peak = heap_phase_peak();
        long allocs = heap_phase_allocs();
        heap_phase_end();
        printf("  p1_fast_sort ×10：相位内分配 %ld 次，存活堆峰值增量 %ld 字节 "
               "（全局跟踪峰值 %ld 字节，含验收程序自身数组）\n",
               allocs, peak, hb_global_peak);
        if (peak > (long)GATE_HEAP_BYTES || allocs != 0) { gate5_ok = 0; fails++; }
        printf("  门限 %u 字节（1 MiB）：%s\n", GATE_HEAP_BYTES,
               peak <= (long)GATE_HEAP_BYTES ? "PASS" : "FAIL");
        printf("  说明：p1_fast_sort 的 n 字工作区是 BSS 静态复用池 "
               "(%u int = %u 字节，非堆)；超 %u 条自动降级零堆原地 MSD。\n",
               400000u, 400000u * (unsigned)sizeof(int), 400000u);

        /* 显式 buf 接口同样验证：buf 外部提供时函数内 0 分配 */
        heap_phase_begin();
        for (int r = 0; r < 10; r++) {
            memcpy(work, master, n * sizeof(int));
            p1_radix_sort_buf(work, n, extbuf);
        }
        long peak2 = heap_phase_peak();
        long allocs2 = heap_phase_allocs();
        heap_phase_end();
        printf("  p1_radix_sort_buf ×10（外部 buf）：相位内分配 %ld 次，峰值增量 %ld 字节：%s\n",
               allocs2, peak2, (allocs2 == 0 && peak2 == 0) ? "PASS" : "FAIL");
        if (allocs2 != 0 || peak2 != 0) { gate5_ok = 0; fails++; }

        free(master); free(work); free(extbuf);
    }

    /* ---------- 汇总 ---------- */
    printf("\n======================================================================\n");
    printf(" 门1 升序且与 qsort 逐元素相等      : %s\n", gate1_ok ? "PASS" : "FAIL");
    printf(" 门2 全相同输出与原输入逐个相等      : %s\n", gate2_ok ? "PASS" : "FAIL");
    printf(" 门3 n=4100  <=10 ns/条             : %s\n", gate3_ok ? "PASS" : "FAIL");
    printf(" 门4 n=380000 <=10 ns/条            : %s\n", gate4_ok ? "PASS" : "FAIL");
    printf(" 门5 排序堆峰值 <= 1 MiB             : %s\n", gate5_ok ? "PASS" : "FAIL");
    printf("======================================================================\n");
    int all = gate1_ok && gate2_ok && gate3_ok && gate4_ok && gate5_ok;
    printf(" 五条同时达到：%s（fails=%d）\n", all ? "是 —— ACCEPT ALL PASS" : "否", fails);
    return all ? 0 : 1;
}
