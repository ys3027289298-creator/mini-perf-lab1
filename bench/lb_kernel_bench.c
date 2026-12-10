/*
 * lb_fast 内核基准：1e4 .. 1e8 全规模的批量吞吐与单查延迟。
 *
 * 测量口径（避免小时间被计时器开销淹没、避免结果被编译器消除）：
 *   - 批量吞吐：一次调用处理 M 个 key（结果写入 out[]，随后校验和消费），
 *     每轮整段计时，报告多轮的中位数/最小值 ns/query；
 *   - 单查延迟：rdtscp 包裹单次调用，采样 N 次，报告 min/p10/median（ns），
 *     TSC 频率用 clock_gettime 标定；
 *   - 正确性：对随机 key 与逐元素线性扫描对拍（大表减少抽查 key 数）。
 *
 * 编译（Makefile 已接好）：
 *   gcc -O3 -march=native -Iinclude bench/lb_kernel_bench.c src/lb_fast.c -o lb_kernel_bench
 */
#define _POSIX_C_SOURCE 200809L
#include "lb_fast.h"

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include <x86intrin.h>

static uint64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static unsigned g_rs = 0x9e3779b9u;
static uint32_t xr32(void) {
    uint32_t x = g_rs;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    g_rs = x;
    return x;
}

static size_t linear_lb(const int *a, size_t n, int key) {
    for (size_t i = 0; i < n; i++)
        if (a[i] >= key) return i;
    return n;
}

static int cmp_u64(const void *x, const void *y) {
    uint64_t a = *(const uint64_t *)x, b = *(const uint64_t *)y;
    return (a > b) - (a < b);
}

/* 标定 TSC 每 tick 对应多少 ns */
static double tsc_ns_per_tick(void) {
    uint64_t t0 = now_ns();
    uint64_t c0 = __rdtsc();
    while (now_ns() - t0 < 40000000u) { /* 忙等 40ms */ }
    uint64_t c1 = __rdtsc();
    uint64_t t1 = now_ns();
    return (double)(t1 - t0) / (double)(c1 - c0);
}

#define MKEY 100000u
#define NLAT 20000u
#define ROUNDS 9

static void run_size(size_t n, double ns_per_tick) {
    int *a = (int *)malloc(n * sizeof(int));
    if (!a) { printf("n=%zu malloc 失败\n", n); return; }
    /* 单调宽域有序表：a[i] 从 0 平滑增到 ~1,000,003，O(n) 生成 */
    for (size_t i = 0; i < n; i++)
        a[i] = (int)((uint64_t)i * 1000003ull / n);

    lb_index_t *ix = lb_index_build_i32(a, n);
    if (!ix) { printf("n=%zu index build 失败\n", n); free(a); return; }

    int *keys = (int *)malloc(MKEY * sizeof(int));
    uint64_t *out = (uint64_t *)malloc(MKEY * sizeof(uint64_t));
    for (unsigned k = 0; k < MKEY; k++)
        keys[k] = (int)(xr32() % 1000006u) - 2; /* [-2,1000003]：基本落在表值范围内，走完整索引路径 */

    /* ---- 正确性对拍 ---- */
    size_t nchk = (n <= 1000000u) ? 2000u : 64u;
    int bad = 0;
    for (size_t k = 0; k < nchk; k++) {
        int key = keys[k * (MKEY / nchk)];
        size_t want = linear_lb(a, n, key);
        uint64_t bp[1], ip[1]; int kk = key;
        lb_lower_bound_batch_i32(a, n, &kk, 1, bp);
        lb_index_batch_i32(ix, &kk, 1, ip);
        size_t sp = lb_index_lower_bound(ix, key);
        if ((size_t)bp[0] != want || (size_t)ip[0] != want || sp != want) {
            printf("  MISMATCH n=%zu key=%d want=%zu plain=%llu idx=%llu single=%zu\n",
                   n, key, want, (unsigned long long)bp[0],
                   (unsigned long long)ip[0], sp);
            bad++;
            if (bad > 3) break;
        }
    }
    /* 越界语义 */
    {
        int hi = 2000000000;
        if (lb_index_lower_bound(ix, hi) != n) {
            printf("  MISMATCH key>all n=%zu got=%zu\n", n,
                   lb_index_lower_bound(ix, hi)); bad++;
        }
        int lo = -2000000000;
        if (lb_index_lower_bound(ix, lo) != 0) {
            printf("  MISMATCH key<all n=%zu got=%zu\n", n,
                   lb_index_lower_bound(ix, lo)); bad++;
        }
    }

    /* ---- 批量吞吐（整段计时，结果校验和消费） ---- */
    volatile uint64_t checksum = 0;
    uint64_t idx_t[ROUNDS], pl_t[ROUNDS];
    for (int r = 0; r < ROUNDS; r++) {
        uint64_t t0 = now_ns();
        lb_index_batch_i32(ix, keys, MKEY, out);
        idx_t[r] = now_ns() - t0;
        for (unsigned k = 0; k < MKEY; k += 997) checksum += out[k];
    }
    for (int r = 0; r < ROUNDS; r++) {
        uint64_t t0 = now_ns();
        lb_lower_bound_batch_i32(a, n, keys, MKEY, out);
        pl_t[r] = now_ns() - t0;
        for (unsigned k = 0; k < MKEY; k += 997) checksum += out[k];
    }
    qsort(idx_t, ROUNDS, sizeof(uint64_t), cmp_u64);
    qsort(pl_t, ROUNDS, sizeof(uint64_t), cmp_u64);
    double idx_med = (double)idx_t[ROUNDS / 2] / MKEY;
    double idx_min = (double)idx_t[0] / MKEY;
    double pl_med = (double)pl_t[ROUNDS / 2] / MKEY;
    double pl_min = (double)pl_t[0] / MKEY;

    /* ---- 单查延迟（rdtscp 采样） ---- */
    uint64_t lat_idx[NLAT], lat_pl[NLAT];
    for (unsigned i = 0; i < NLAT; i++) {
        int key = keys[i % MKEY];
        unsigned aux;
        uint64_t c0 = __rdtscp(&aux);
        size_t p = lb_index_lower_bound(ix, key);
        uint64_t c1 = __rdtscp(&aux);
        lat_idx[i] = c1 - c0;
        checksum += (uint64_t)p;
    }
    for (unsigned i = 0; i < NLAT; i++) {
        int key = keys[i % MKEY];
        unsigned aux;
        uint64_t c0 = __rdtscp(&aux);
        size_t p = lb_lower_bound_i32(a, n, key);
        uint64_t c1 = __rdtscp(&aux);
        lat_pl[i] = c1 - c0;
        checksum += (uint64_t)p;
    }
    qsort(lat_idx, NLAT, sizeof(uint64_t), cmp_u64);
    qsort(lat_pl, NLAT, sizeof(uint64_t), cmp_u64);
    double ix_lat_min = lat_idx[0] * ns_per_tick;
    double ix_lat_p10 = lat_idx[NLAT / 10] * ns_per_tick;
    double ix_lat_med = lat_idx[NLAT / 2] * ns_per_tick;
    double pl_lat_min = lat_pl[0] * ns_per_tick;
    double pl_lat_p10 = lat_pl[NLAT / 10] * ns_per_tick;
    double pl_lat_med = lat_pl[NLAT / 2] * ns_per_tick;

    printf("n=%10zu | 正确性 %s | 目录 %8.1f KiB | 表副本 %8.1f MiB\n",
           n, bad ? "FAIL" : "OK",
           lb_index_dir_bytes(ix) / 1024.0,
           lb_index_table_bytes(ix) / (1024.0 * 1024.0));
    printf("           批量吞吐 index : med=%7.2f ns/q  min=%7.2f ns/q\n",
           idx_med, idx_min);
    printf("           批量吞吐 plain : med=%7.2f ns/q  min=%7.2f ns/q\n",
           pl_med, pl_min);
    printf("           单查延迟 index : min=%6.1f  p10=%6.1f  med=%7.1f ns\n",
           ix_lat_min, ix_lat_p10, ix_lat_med);
    printf("           单查延迟 plain : min=%6.1f  p10=%6.1f  med=%7.1f ns\n",
           pl_lat_min, pl_lat_p10, pl_lat_med);
    (void)checksum;

    lb_index_free(ix);
    free(a); free(keys); free(out);
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    double ns_per_tick = tsc_ns_per_tick();
    printf("TSC 标定: %.4f ns/tick\n", ns_per_tick);
    size_t sizes[] = {2000, 10000, 100000, 1000000, 10000000, 100000000};
    for (unsigned i = 0; i < sizeof(sizes) / sizeof(sizes[0]); i++)
        run_size(sizes[i], ns_per_tick);
    printf("lb_kernel_bench 完成\n");
    return 0;
}
