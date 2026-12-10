/*
 * test_fsort.c —— fsort 内核的 C 层正确性自检 + 四点规模探针。
 *
 *   ./build/plain/test_fsort            跑自检并打印 2k/20k/200k/1M 表
 *   ./build/plain/test_fsort --check    只跑自检（CI 用）
 *
 * 退出码：0 全部正确；1 有错误。计时/比较量只打印，验收门禁在
 * bench/sort_acceptance.py（Python/ctypes 口径）统一判定。
 */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <time.h>
#include "fsort.h"

static double now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1e6 + (double)ts.tv_nsec / 1e3;
}

static int qcmp(const void *p, const void *q) {
    int x = *(const int *)p, y = *(const int *)q;
    return (x > y) - (x < y);
}

static unsigned rng_state = 20261211u;
static unsigned xr(void) {
    unsigned x = rng_state;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    rng_state = x;
    return x;
}

typedef void (*fill_fn)(int *a, size_t n);
static void fill_mod37(int *a, size_t n) { for (size_t i=0;i<n;i++) a[i]=(int)((i*37)%1000); }
static void fill_rand32(int *a, size_t n) { for (size_t i=0;i<n;i++) a[i]=(int)(xr() ^ (xr()>>1)); }
static void fill_rand1k(int *a, size_t n)  { for (size_t i=0;i<n;i++) a[i]=(int)(xr()%1000); }
static void fill_sorted(int *a, size_t n)  { for (size_t i=0;i<n;i++) a[i]=(int)i; }
static void fill_reverse(int *a, size_t n) { for (size_t i=0;i<n;i++) a[i]=(int)(n-1-i); }
static void fill_equal(int *a, size_t n)   { for (size_t i=0;i<n;i++) a[i]=42; }
static void fill_nearly(int *a, size_t n) {
    for (size_t i=0;i<n;i++) a[i]=(int)i;
    size_t sw = n/100 + 1;
    for (size_t k=0;k<sw;k++) { size_t i=xr()%n, j=xr()%n; int t=a[i]; a[i]=a[j]; a[j]=t; }
}

typedef struct { int *in; size_t n; const char *tag; } EdgeCase;

static int explicit_edge_cases(void) {
    int fails = 0;
    int c1[] = {INT32_MIN, -1, 0, 1, INT32_MAX};
    int c2[] = {5, 5, 5, 1, 1, 2, 0, 0, -1, -1};
    int c3[] = {INT32_MAX, 0, INT32_MIN};
    int c4[] = {2};
    int c5[] = {0};
    int c6[] = {-3, -2, -1, 0, 1, 2, 3};
    int c7[] = {100, -100, 0, 0, 100, -100};
    int c8[] = {7, 7, 7};
    EdgeCase cases[8] = {
        {c1, 5, "extremes"}, {c2, 10, "dups-neg"}, {c3, 3, "min-mid-max"},
        {c4, 1, "single"}, {c5, 1, "zero"}, {c6, 7, "sorted-neg"},
        {c7, 6, "sym-dup"}, {c8, 3, "all-eq"},
    };
    for (int c=0;c<8;c++) {
        int *work = malloc(cases[c].n * sizeof(int));
        int *ref  = malloc(cases[c].n * sizeof(int));
        memcpy(work, cases[c].in, cases[c].n*sizeof(int));
        memcpy(ref, cases[c].in, cases[c].n*sizeof(int));
        qsort(ref, cases[c].n, sizeof(int), qcmp);
        fs_cmp_reset();
        fs_sort_i32(work, cases[c].n);
        if (memcmp(work, ref, cases[c].n*sizeof(int)) != 0) {
            printf("edge %s FAIL\n", cases[c].tag); fails++;
        }
        free(work); free(ref);
    }
    return fails;
}

static void sweep_point(const char *pname, fill_fn fill, size_t n, int reps) {
    int *base = malloc(n*sizeof(int));
    int *work = malloc(n*sizeof(int));
    int *ref  = malloc(n*sizeof(int));
    fill(base, n);
    memcpy(ref, base, n*sizeof(int));
    qsort(ref, n, sizeof(int), qcmp);

    double best = 1e18;
    uint64_t cmp = 0;
    for (int r = 0; r < reps; r++) {
        memcpy(work, base, n*sizeof(int));
        fs_cmp_reset();
        double t0 = now_us();
        fs_sort_i32(work, n);
        double dt = now_us() - t0;
        if (dt < best) best = dt;
        cmp = fs_cmp_count();
    }
    if (memcmp(work, ref, n*sizeof(int)) != 0) {
        printf("  %-9s n=%8zu MISMATCH\n", pname, n);
        exit(1);
    }
    double ratio = (double)cmp / (double)n;
    const char *gate = (ratio <= 20.0) ? "cmp<=20n OK" : "cmp>20n !!FAIL";
    printf("  %-9s n=%8zu cmp=%12llu cmp/n=%7.2f best=%9.3f us  %s\n",
           pname, n, (unsigned long long)cmp, ratio, best, gate);
    free(base); free(work); free(ref);
}

int main(int argc, char **argv) {
    setbuf(stdout, NULL);
    printf("kernel: %s\n", fs_kernel_name());
    int fails = fs_selfcheck();
    fails += explicit_edge_cases();
    printf("selfcheck fails=%d\n", fails);
    if (argc >= 2 && strcmp(argv[1], "--check") == 0)
        return fails ? 1 : 0;

    /* 参考内核：计数 introsort 在两千档的同口径表（不参与生产门禁）。 */
    printf("== reference: fs_introsort_i32 n=2000 ==\n");
    {
        struct { const char *name; fill_fn fill; } pats[] = {
            {"mod37", fill_mod37}, {"rand32", fill_rand32}, {"rand1k", fill_rand1k},
            {"sorted", fill_sorted}, {"reverse", fill_reverse}, {"equal", fill_equal},
            {"nearly", fill_nearly},
        };
        size_t n = 2000;
        int *base = malloc(n*sizeof(int)), *work = malloc(n*sizeof(int)), *ref = malloc(n*sizeof(int));
        for (size_t pi = 0; pi < sizeof(pats)/sizeof(pats[0]); pi++) {
            pats[pi].fill(base, n);
            memcpy(ref, base, n*sizeof(int)); qsort(ref, n, sizeof(int), qcmp);
            double best = 1e18; uint64_t cmp = 0;
            for (int r = 0; r < 200; r++) {
                memcpy(work, base, n*sizeof(int));
                fs_cmp_reset();
                double t0 = now_us();
                fs_introsort_i32(work, n);
                double dt = now_us() - t0;
                if (dt < best) best = dt;
                cmp = fs_cmp_count();
            }
            int ok = (memcmp(work, ref, n*sizeof(int)) == 0);
            if (!ok) { printf("  intro %s MISMATCH\n", pats[pi].name); fails++; }
            printf("  %-9s cmp/n=%7.2f best=%9.3f us %s\n",
                   pats[pi].name, (double)cmp/n, best, ok ? "ok" : "WRONG");
        }
        free(base); free(work); free(ref);
    }

    struct { const char *name; fill_fn fill; } pats[] = {
        {"mod37", fill_mod37}, {"rand32", fill_rand32}, {"rand1k", fill_rand1k},
        {"sorted", fill_sorted}, {"reverse", fill_reverse}, {"equal", fill_equal},
        {"nearly", fill_nearly},
    };
    size_t sizes[] = {2000, 20000, 200000, 1000000};
    int reps[] = {300, 100, 30, 10};
    for (size_t si = 0; si < 4; si++) {
        printf("== n=%zu ==\n", sizes[si]);
        for (size_t pi = 0; pi < sizeof(pats)/sizeof(pats[0]); pi++)
            sweep_point(pats[pi].name, pats[pi].fill, sizes[si], reps[si]);
    }
    return fails ? 1 : 0;
}
