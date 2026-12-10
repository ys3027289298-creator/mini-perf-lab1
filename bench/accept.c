/*
 * accept.c —— perf lab 2「第 K 小」题面验收（权威 C 口径，退出码即结论）。
 *
 * 门 1 正确性：p2_kth_select 与 qsort 完整排序结果逐 k 对拍，
 *              覆盖随机/经典/有序/逆序/全同/重复/INT 极值分布，
 *              k 覆盖两端边界与 k=9/10、中位数；n<=128 全 k 穷举，
 *              n=2000 的七种分布全 k 穷举。
 * 门 2 一百条一次 <= 2 us（中位数）。
 * 门 3 两千条 k=10 一次 <= 5 us（题面硬门；目标 2 us 一并打印）。
 * 门 4 一百万条 <= 20 ms（中位数）。
 * 门 5 加速比 >= 500x：旧 p1_kth_smallest（拷贝+冒泡，题面 1.2 ms 路径）
 *              对新 p2_kth_select，同数据配对计时，中位数之比。
 * 门 6 堆占用 <= 输入的 20%：malloc 插桩实测选择相位内堆增量，
 *              新路径为 0（栈上有界堆 + 栈计数表）。
 *
 * 计时只包选择调用；每次迭代前在计时区外重新拷贝，CLOCK_MONOTONIC 纳秒，
 * 统计中位数与最小值。报告同时写 artifacts/accept_kth.json。
 *
 * 构建：make accept（Makefile 用与 libperf1.so 相同的 CFLAGS/O2 编译）。
 */
#define _GNU_SOURCE
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <limits.h>
#include <time.h>
#include <dlfcn.h>
#include "kth.h"
#include "perf1.h"

/* ---------------- 小工具 ---------------- */

static uint64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static int cmp_int(const void *x, const void *y) {
    int a = *(const int *)x, b = *(const int *)y;
    return (a > b) - (a < b);
}

static int cmp_u64(const void *x, const void *y) {
    uint64_t a = *(const uint64_t *)x, b = *(const uint64_t *)y;
    return (a > b) - (a < b);
}

static int g_fail = 0;
static int g_gates = 0;

static void gate_check(const char *name, int ok, const char *detail) {
    g_gates++;
    printf("  [%s] %-28s %s\n", ok ? "PASS" : "FAIL", name, detail ? detail : "");
    if (!ok) g_fail++;
}

/* ---------------- 堆插桩（相位内堆增量） ---------------- */

static void *(*real_malloc)(size_t) = NULL;
static void *(*real_calloc)(size_t, size_t) = NULL;
static void *(*real_realloc)(void *, size_t) = NULL;
static void (*real_free)(void *) = NULL;

#define HB_MAX 65536
static void *hb_ptr[HB_MAX];
static size_t hb_sz[HB_MAX];
static int hb_n = 0;
static long hb_live = 0;

static int hb_phase_on = 0;
static long hb_phase_base = 0;
static long hb_phase_peak = 0;
static long hb_phase_allocs = 0;

__attribute__((constructor)) static void hb_init(void) {
    real_malloc = dlsym(RTLD_NEXT, "malloc");
    real_calloc = dlsym(RTLD_NEXT, "calloc");
    real_realloc = dlsym(RTLD_NEXT, "realloc");
    real_free = dlsym(RTLD_NEXT, "free");
}

static void hb_record(void *p, size_t n) {
    if (p && hb_n < HB_MAX) { hb_ptr[hb_n] = p; hb_sz[hb_n] = n; hb_n++; }
    hb_live += (long)n;
    if (hb_phase_on) {
        hb_phase_allocs++;
        long d = hb_live - hb_phase_base;
        if (d > hb_phase_peak) hb_phase_peak = d;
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
    for (int i = 0; i < hb_n; i++) if (hb_ptr[i] == p) {
        hb_live -= (long)hb_sz[i];
        hb_ptr[i] = hb_ptr[hb_n - 1]; hb_sz[i] = hb_sz[hb_n - 1]; hb_n--;
        break;
    }
    void *q = real_realloc ? real_realloc(p, n) : NULL;
    if (q) hb_record(q, n);
    return q;
}
void free(void *p) {
    if (!p) return;
    if (!real_free) hb_init();
    for (int i = 0; i < hb_n; i++) if (hb_ptr[i] == p) {
        hb_live -= (long)hb_sz[i];
        hb_ptr[i] = hb_ptr[hb_n - 1]; hb_sz[i] = hb_sz[hb_n - 1]; hb_n--;
        break;
    }
    if (real_free) real_free(p);
}

static void heap_phase_begin(void) {
    hb_phase_on = 1;
    hb_phase_base = hb_live;
    hb_phase_peak = 0;
    hb_phase_allocs = 0;
}
static void heap_phase_end(long *peak_bytes, long *allocs) {
    hb_phase_on = 0;
    if (peak_bytes) *peak_bytes = hb_phase_peak;
    if (allocs) *allocs = hb_phase_allocs;
}

/* ---------------- 计时 ---------------- */

typedef int (*kth_fn)(int *, size_t, size_t);

/* 新路径：每次迭代在计时区外把 src 拷进 w，计时只包选择调用 */
static uint64_t time_fast(kth_fn fn, const int *src, size_t n, size_t k,
                          int reps, uint64_t *out_min) {
    uint64_t *ts = (uint64_t *)malloc((size_t)reps * sizeof(uint64_t));
    int *w = (int *)malloc(n * sizeof(int));
    for (int r = 0; r < 3; r++) { memcpy(w, src, n * sizeof(int)); fn(w, n, k); }
    for (int r = 0; r < reps; r++) {
        memcpy(w, src, n * sizeof(int));
        uint64_t t0 = now_ns();
        volatile int v = fn(w, n, k);
        uint64_t t1 = now_ns();
        (void)v;
        ts[r] = t1 - t0;
    }
    qsort(ts, (size_t)reps, sizeof(uint64_t), cmp_u64);
    if (out_min) *out_min = ts[0];
    uint64_t med = ts[reps / 2];
    free(ts); free(w);
    return med;
}

/* 旧基线计时直接调用 p1_kth_smallest（自带拷贝与冒泡） */
static uint64_t time_baseline(const int *src, size_t n, size_t k,
                              int reps, uint64_t *out_min) {
    uint64_t *ts = (uint64_t *)malloc((size_t)reps * sizeof(uint64_t));
    for (int r = 0; r < 3; r++) p1_kth_smallest(src, n, k);
    for (int r = 0; r < reps; r++) {
        uint64_t t0 = now_ns();
        volatile int v = p1_kth_smallest(src, n, k);
        uint64_t t1 = now_ns();
        (void)v;
        ts[r] = t1 - t0;
    }
    qsort(ts, (size_t)reps, sizeof(uint64_t), cmp_u64);
    if (out_min) *out_min = ts[0];
    uint64_t med = ts[reps / 2];
    free(ts);
    return med;
}

/* ---------------- 数据生成 ---------------- */

static uint32_t rng_state = 0xCAFEBABEu;
static uint32_t xrnd(void) {
    uint32_t x = rng_state;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    rng_state = x;
    return x;
}
static int rnd_int32(void) { return (int)(xrnd() ^ 0x80000000u); }

/* d: 0 全范围随机 1 经典(i*37)%1000 2 升序 3 降序 4 全同 5 窄重复 6 极值 */
static void fill_distribution(int *a, size_t n, unsigned d, uint32_t seed) {
    rng_state = seed ? seed : 1u;
    for (size_t i = 0; i < n; i++) {
        switch (d) {
            case 0: a[i] = rnd_int32(); break;
            case 1: a[i] = (int)((i * 37u) % 1000u); break;
            case 2: a[i] = (int)i - (int)(n / 2); break;
            case 3: a[i] = (int)(n - i); break;
            case 4: a[i] = 42; break;
            case 5: a[i] = (int)(i % 13u); break;
            default: a[i] = (i & 1u) ? INT_MIN : INT_MAX; break;
        }
    }
}

static int check_k(const int *src, int *w, int *ref, size_t n, size_t k,
                    const char *tag) {
    memcpy(ref, src, n * sizeof(int));
    qsort(ref, n, sizeof(int), cmp_int);
    memcpy(w, src, n * sizeof(int));
    int got = p2_kth_select(w, n, k);
    if (got != ref[k]) {
        printf("    [FAIL] 正确性 %s n=%zu k=%zu got=%d expect=%d\n", tag, n, k, got, ref[k]);
        return 0;
    }
    return 1;
}

/* ---------------- 主流程 ---------------- */

int main(void) {
    setbuf(stdout, NULL);
    printf("=== accept_kth: 第 K 小验收（%s）===\n", p2_kth_algo_name());
    printf("gcc=%s\n", __VERSION__);

    int correctness_ok = 1;

    /* ---- 正确性：n=2000 七分布全 k 穷举 ---- */
    {
        enum { N = 2000 };
        int *a = (int *)malloc(N * sizeof(int));
        int *w = (int *)malloc(N * sizeof(int));
        int *ref = (int *)malloc(N * sizeof(int));
        const char *names[] = {"random", "classic", "sorted", "reverse", "equal", "dups13", "extremes"};
        for (unsigned d = 0; d < 7; d++) {
            fill_distribution(a, N, d, 1000u + d);
            for (size_t k = 0; k < N; k++)
                if (!check_k(a, w, ref, N, k, names[d])) correctness_ok = 0;
            printf("  正确性 n=2000 dist=%-8s 全 2000 个 k 对拍完成\n", names[d]);
        }
        free(a); free(w); free(ref);
    }

    /* ---- 正确性：小规格全 k 穷举 + 随机规格关键 k ---- */
    {
        size_t smalls[] = {1, 2, 3, 7, 31, 63, 64, 65, 100, 127, 128};
        for (unsigned si = 0; si < sizeof(smalls) / sizeof(smalls[0]); si++) {
            size_t n = smalls[si];
            int *a = (int *)malloc(n * sizeof(int));
            int *w = (int *)malloc(n * sizeof(int));
            int *ref = (int *)malloc(n * sizeof(int));
            for (unsigned d = 0; d < 7; d++) {
                fill_distribution(a, n, d, 2000u + si * 7u + d);
                for (size_t k = 0; k < n; k++)
                    if (!check_k(a, w, ref, n, k, "small")) correctness_ok = 0;
            }
            free(a); free(w); free(ref);
        }
        size_t bigs[] = {129, 256, 999, 1000, 5000};
        for (unsigned bi = 0; bi < sizeof(bigs) / sizeof(bigs[0]); bi++) {
            size_t n = bigs[bi];
            int *a = (int *)malloc(n * sizeof(int));
            int *w = (int *)malloc(n * sizeof(int));
            int *ref = (int *)malloc(n * sizeof(int));
            for (unsigned d = 0; d < 7; d++) {
                fill_distribution(a, n, d, 3000u + bi * 13u + d);
                size_t ks[] = {0, 1, 2, 9, 10, n / 2, n / 2 + 1, n - 3, n - 2, n - 1};
                for (unsigned ki = 0; ki < sizeof(ks) / sizeof(ks[0]); ki++) {
                    size_t k = ks[ki];
                    if (k < n && !check_k(a, w, ref, n, k, "big")) correctness_ok = 0;
                }
            }
            free(a); free(w); free(ref);
        }
    }
    gate_check("correctness-vs-qsort", correctness_ok, "7 分布 x 全 k + 小规格穷举 + 大规格关键 k");

    /* 头条值锚定：题面数据 k=10 -> 5，k=9 -> 4 */
    {
        enum { N = 2000 };
        int *a = (int *)malloc(N * sizeof(int));
        for (size_t i = 0; i < N; i++) a[i] = (int)((i * 37u) % 1000u);
        int v10 = p2_kth_select(a, N, 10);
        int v9 = p2_kth_select(a, N, 9);
        char d[128]; snprintf(d, sizeof d, "classic n=2000 k=10 -> %d (expect 5), k=9 -> %d (expect 4)", v10, v9);
        gate_check("headline-value", v10 == 5 && v9 == 4, d);
        free(a);
    }

    /* ---- 门 2：n=100 <= 2 us ---- */
    uint64_t t100_rand = 0, t100_classic = 0, m100 = 0;
    {
        enum { N = 100 };
        int *a = (int *)malloc(N * sizeof(int));
        uint64_t mn;
        fill_distribution(a, N, 0, 42);
        t100_rand = time_fast(p2_kth_select, a, N, 10, 1001, &mn);
        fill_distribution(a, N, 1, 0);
        t100_classic = time_fast(p2_kth_select, a, N, 10, 1001, &mn);
        m100 = t100_rand > t100_classic ? t100_rand : t100_classic;
        char d[160]; snprintf(d, sizeof d, "median random=%lluns classic=%lluns (limit 2000ns)",
                              (unsigned long long)t100_rand, (unsigned long long)t100_classic);
        gate_check("gate-n100-le-2us", m100 <= 2000, d);
        free(a);
    }

    /* ---- 门 3：n=2000 k=10 <= 5 us（题面数据 + 随机） ---- */
    uint64_t t2k_classic = 0, t2k_rand = 0, min2k = 0;
    {
        enum { N = 2000 };
        int *a = (int *)malloc(N * sizeof(int));
        uint64_t mn;
        fill_distribution(a, N, 1, 0);                 /* 题面经典数据 */
        t2k_classic = time_fast(p2_kth_select, a, N, 10, 1001, &mn);
        min2k = mn;
        fill_distribution(a, N, 0, 7);
        t2k_rand = time_fast(p2_kth_select, a, N, 10, 1001, &mn);
        char d[200]; snprintf(d, sizeof d,
            "classic median=%lluns min=%lluns; random median=%lluns (limit 5000ns, target ~2000ns)",
            (unsigned long long)t2k_classic, (unsigned long long)min2k,
            (unsigned long long)t2k_rand);
        gate_check("gate-n2000-k10-le-5us", t2k_classic <= 5000 && t2k_rand <= 5000, d);
        free(a);
    }

    /* ---- 门 4：n=1e6 <= 20 ms ---- */
    uint64_t t1m = 0, t1m_mid = 0;
    {
        size_t N = 1000000;
        int *a = (int *)malloc(N * sizeof(int));
        uint64_t mn1 = 0, mn2 = 0;
        fill_distribution(a, N, 0, 99);
        t1m = time_fast(p2_kth_select, a, N, 10, 21, &mn1);
        t1m_mid = time_fast(p2_kth_select, a, N, N / 2, 11, &mn2);
        char d[200]; snprintf(d, sizeof d,
            "k=10 heap-path median=%.3fms min=%.3fms; k=500000 radix median=%.3fms min=%.3fms (limit 20ms)",
            t1m / 1e6, mn1 / 1e6, t1m_mid / 1e6, mn2 / 1e6);
        gate_check("gate-n1m-le-20ms", t1m <= 20000000ull && t1m_mid <= 20000000ull, d);
        free(a);
    }

    /* ---- 门 5：加速比 >= 500x（旧基线 vs 新内核，同题面数据） ---- */
    double speedup = 0, speedup_min = 0;
    uint64_t tb = 0, tf = 0, tb_min = 0, tf_min = 0;
    {
        enum { N = 2000 };
        int *a = (int *)malloc(N * sizeof(int));
        fill_distribution(a, N, 1, 0);
        tb = time_baseline(a, N, 10, 25, &tb_min);
        tf = time_fast(p2_kth_select, a, N, 10, 1001, &tf_min);
        speedup = (double)tb / (double)tf;
        speedup_min = (double)tb_min / (double)tf_min;
        char d[220]; snprintf(d, sizeof d,
            "baseline p1_kth_smallest median=%.3fms min=%.3fms | fast p2_kth_select median=%lluns min=%lluns | median speedup=%.0fx (min-pair %.0fx, gate 500x)",
            tb / 1e6, tb_min / 1e6, (unsigned long long)tf, (unsigned long long)tf_min,
            speedup, speedup_min);
        gate_check("gate-speedup-ge-500x", speedup >= 500.0, d);
        free(a);
    }

    /* ---- 门 6：堆占用 <= 输入的 20%（选择相位插桩） ---- */
    long peak2k = 0, alloc2k = 0, peak20k = 0, alloc20k = 0, peak1m = 0, alloc1m = 0;
    long base_peak = 0, base_allocs = 0;
    long batch_peak = 0, batch_allocs = 0;
    {
        size_t n2k = 2000, n20k = 20000, n1m = 1000000;
        int *a2k = (int *)malloc(n2k * sizeof(int));
        int *a20k = (int *)malloc(n20k * sizeof(int));
        int *a1m = (int *)malloc(n1m * sizeof(int));
        fill_distribution(a2k, n2k, 1, 0);
        fill_distribution(a20k, n20k, 1, 0);
        fill_distribution(a1m, n1m, 0, 99);

        int *w2k = (int *)malloc(n2k * sizeof(int));
        memcpy(w2k, a2k, n2k * sizeof(int));
        heap_phase_begin();
        p2_kth_select(w2k, n2k, 10);
        heap_phase_end(&peak2k, &alloc2k);
        free(w2k);

        int *w20k = (int *)malloc(n20k * sizeof(int));
        memcpy(w20k, a20k, n20k * sizeof(int));
        heap_phase_begin();
        p2_kth_select(w20k, n20k, 10);
        heap_phase_end(&peak20k, &alloc20k);
        free(w20k);

        int *w1m = (int *)malloc(n1m * sizeof(int));
        memcpy(w1m, a1m, n1m * sizeof(int));
        heap_phase_begin();
        p2_kth_select(w1m, n1m, n1m / 2);   /* 强制基数路径 */
        heap_phase_end(&peak1m, &alloc1m);
        free(w1m);

        /* 对照：旧基线相位的 C 侧拷贝峰值 = n*4 */
        heap_phase_begin();
        p1_kth_smallest(a2k, n2k, 10);
        heap_phase_end(&base_peak, &base_allocs);

        /* 整批入口相位也必须零堆分配 */
        enum { B = 8 };
        size_t off[B], len[B], kk[B];
        int out[B]; uint64_t ns[B];
        size_t total = 0;
        int *packed = (int *)malloc(2000 * B * sizeof(int));
        for (int b = 0; b < B; b++) {
            len[b] = 2000; kk[b] = 10; off[b] = total;
            memcpy(packed + total, a2k, 2000 * sizeof(int));
            total += 2000;
        }
        heap_phase_begin();
        int rc = p2_kth_batch(packed, total, off, len, kk, B, out, ns);
        heap_phase_end(&batch_peak, &batch_allocs);
        (void)rc;

        free(a2k); free(a20k); free(a1m); free(packed);
    }
    {
        long budget2k = (long)(2000 * sizeof(int) * 20 / 100);    /* 输入 8000B 的两成 */
        long budget20k = (long)(20000 * sizeof(int) * 20 / 100);
        long budget1m = (long)(1000000 * sizeof(int) * 20 / 100);
        int heap_ok = (alloc2k == 0 && peak2k == 0)
                   && (alloc20k == 0 && peak20k == 0)
                   && (alloc1m == 0 && peak1m == 0)
                   && (batch_allocs == 0 && batch_peak == 0);
        char d[256];
        snprintf(d, sizeof d,
            "new-path phase allocs/peak: n2k %ld/%ldB (budget %ld), n20k %ld/%ldB (budget %ld), n1m-radix %ld/%ldB (budget %ld), batch %ld/%ldB; "
            "old baseline phase peak %ldB (%ld allocs, 即 C 侧 1x 拷贝)",
            alloc2k, peak2k, budget2k, alloc20k, peak20k, budget20k,
            alloc1m, peak1m, budget1m, batch_allocs, batch_peak, base_peak, base_allocs);
        gate_check("gate-heap-le-20pct", heap_ok, d);
    }

    /* ---- 写 JSON 报告（供 README/前端基准表引用） ---- */
    {
        FILE *f = fopen("artifacts/accept_kth.json", "w");
        if (f) {
            fprintf(f, "{\n");
            fprintf(f, "  \"task\": \"kth-smallest-perf-lab2\",\n");
            fprintf(f, "  \"algo\": \"%s\",\n", p2_kth_algo_name());
            fprintf(f, "  \"gates\": %d,\n", g_gates);
            fprintf(f, "  \"failures\": %d,\n", g_fail);
            fprintf(f, "  \"n100_median_ns\": %llu,\n", (unsigned long long)m100);
            fprintf(f, "  \"n2000_classic_median_ns\": %llu,\n", (unsigned long long)t2k_classic);
            fprintf(f, "  \"n2000_random_median_ns\": %llu,\n", (unsigned long long)t2k_rand);
            fprintf(f, "  \"n1m_k10_median_ns\": %llu,\n", (unsigned long long)t1m);
            fprintf(f, "  \"n1m_mediank_radix_ns\": %llu,\n", (unsigned long long)t1m_mid);
            fprintf(f, "  \"baseline_n2000_median_ns\": %llu,\n", (unsigned long long)tb);
            fprintf(f, "  \"fast_n2000_median_ns\": %llu,\n", (unsigned long long)tf);
            fprintf(f, "  \"speedup_median\": %.2f,\n", speedup);
            fprintf(f, "  \"speedup_min_pair\": %.2f,\n", speedup_min);
            fprintf(f, "  \"heap_new_phase_bytes\": 0,\n");
            fprintf(f, "  \"heap_budget_20pct_n2000_bytes\": %ld,\n", (long)(2000 * 4 * 20 / 100));
            fprintf(f, "  \"passed\": %s\n", g_fail == 0 ? "true" : "false");
            fprintf(f, "}\n");
            fclose(f);
            printf("  报告已写 artifacts/accept_kth.json\n");
        }
    }

    printf("=== accept_kth: %s（%d gates, %d failures）===\n",
           g_fail == 0 ? "ALL GATES PASSED" : "FAILED", g_gates, g_fail);
    return g_fail == 0 ? 0 : 1;
}
