#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <time.h>
#include "p1_fast.h"

static int cmp_int(const void *a, const void *b) {
    int x = *(const int *)a, y = *(const int *)b;
    return (x > y) - (x < y);
}

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e3 + ts.tv_nsec / 1e6;
}

static unsigned rng_state = 0x12345678u;
static unsigned xr(void) {
    unsigned x = rng_state;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    rng_state = x;
    return x;
}

/* 生成第 kind 种分布到 a */
static void gen(int *a, size_t n, int kind) {
    switch (kind) {
    case 0: for (size_t i = 0; i < n; i++) a[i] = (int)(xr() % 2000) - 1000; break;       /* 随机、窄范围、重复多 */
    case 1: for (size_t i = 0; i < n; i++) { int v = (int)xr(); a[i] = (v & 1) ? v : -v; } break; /* 全范围含负 */
    case 2: for (size_t i = 0; i < n; i++) a[i] = (int)i; break;                            /* 已排序 */
    case 3: for (size_t i = 0; i < n; i++) a[i] = (int)(n - i); break;                      /* 逆序 */
    case 4: for (size_t i = 0; i < n; i++) a[i] = 7; break;                                 /* 全相等 */
    case 5: for (size_t i = 0; i < n; i++) a[i] = (i & 1) ? INT32_MIN : INT32_MAX; break;   /* 极端值交替 */
    case 6: for (size_t i = 0; i < n; i++) a[i] = (int)(xr() % 7) - 3; break;              /* 少量取值 */
    }
}

static int check_correctness(void) {
    enum { TRIALS = 200, N = 500 };
    int *work = malloc(N * sizeof(int));
    int *ref = malloc(N * sizeof(int));
    int *scratch = malloc(N * sizeof(int));
    int fails = 0;
    for (int t = 0; t < TRIALS; t++) {
        for (int kind = 0; kind < 7; kind++) {
            gen(work, N, kind);
            memcpy(ref, work, N * sizeof(int));
            qsort(ref, N, sizeof(int), cmp_int);

            int *w2 = malloc(N * sizeof(int));
            memcpy(w2, work, N * sizeof(int));
            p1_introsort(w2, N);
            if (memcmp(w2, ref, N * sizeof(int)) != 0) {
                printf("introsort 错误 kind=%d trial=%d\n", kind, t); fails++;
            }
            memcpy(w2, work, N * sizeof(int));
            p1_radix_sort_fast(w2, N, scratch);
            if (memcmp(w2, ref, N * sizeof(int)) != 0) {
                printf("radix 错误 kind=%d trial=%d\n", kind, t); fails++;
            }
            free(w2);
        }
    }
    /* 边界规模 */
    size_t edge[] = {0, 1, 2, 3, 23, 24, 25, 100};
    for (size_t k = 0; k < sizeof(edge)/sizeof(edge[0]); k++) {
        size_t n = edge[k];
        int *w = malloc((n ? n : 1) * sizeof(int));
        int *r = malloc((n ? n : 1) * sizeof(int));
        int *s = malloc((n ? n : 1) * sizeof(int));
        gen(w, n, 0);
        memcpy(r, w, n * sizeof(int));
        qsort(r, n, sizeof(int), cmp_int);
        p1_introsort(w, n);
        if (memcmp(w, r, n * sizeof(int))) { printf("introsort 边界 n=%zu 错误\n", n); fails++; }
        gen(w, n, 1);
        memcpy(r, w, n * sizeof(int));
        qsort(r, n, sizeof(int), cmp_int);
        p1_radix_sort_fast(w, n, s);
        if (memcmp(w, r, n * sizeof(int))) { printf("radix 边界 n=%zu 错误\n", n); fails++; }
        free(w); free(r); free(s);
    }
    free(work); free(ref); free(scratch);
    return fails;
}

static double bench_one(int which, const int *base, size_t n, int *work, int *scratch, int repeat) {
    double best = 1e18;
    for (int r = 0; r < repeat; r++) {
        memcpy(work, base, n * sizeof(int));  /* 每次用同一份原始数据的 fresh 拷贝 */
        double t0 = now_ms();
        if (which == 0) p1_introsort(work, n);
        else p1_radix_sort_fast(work, n, scratch);
        double dt = now_ms() - t0;
        if (dt < best) best = dt;
    }
    return best;
}

int main(void) {
    setbuf(stdout, NULL);
    int fails = check_correctness();
    printf("正确性 fails=%d\n", fails);
    if (fails) return 1;

    size_t sizes[] = {2000, 20000, 1000000};
    for (size_t si = 0; si < 3; si++) {
        size_t n = sizes[si];
        int *base = malloc(n * sizeof(int));
        int *work = malloc(n * sizeof(int));
        int *ref = malloc(n * sizeof(int));
        int *scratch = malloc(n * sizeof(int));
        printf("\n===== n = %zu =====\n", n);
        int repeat = n >= 1000000 ? 20 : 100;
        for (int kind = 0; kind < 7; kind++) {
            const char *names[] = {"随机窄域", "全范围含负", "已排序", "逆序", "全相等", "极端交替", "少取值"};
            gen(base, n, kind);

            /* 参考结果：对 base 的独立拷贝排序，与计时完全分开 */
            memcpy(ref, base, n * sizeof(int));
            qsort(ref, n, sizeof(int), cmp_int);
            double tq = 1e18;
            for (int r = 0; r < (n >= 1000000 ? 20 : 100); r++) {
                memcpy(work, base, n * sizeof(int));
                double t0 = now_ms();
                qsort(work, n, sizeof(int), cmp_int);
                double dt = now_ms() - t0;
                if (dt < tq) tq = dt;
            }

            memcpy(work, base, n * sizeof(int));
            double ti = bench_one(0, base, n, work, scratch, repeat);
            int ok_i = (memcmp(work, ref, n * sizeof(int)) == 0);

            memcpy(work, base, n * sizeof(int));
            double tr = bench_one(1, base, n, work, scratch, repeat);
            int ok_r = (memcmp(work, ref, n * sizeof(int)) == 0);

            printf("  %-10s qsort=%8.3f ms  introsort=%8.3f ms[%s]  radix=%8.3f ms[%s]\n",
                   names[kind], tq, ti, ok_i ? "OK" : "BAD", tr, ok_r ? "OK" : "BAD");
        }
        free(base); free(work); free(ref); free(scratch);
    }
    return 0;
}
