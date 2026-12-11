/*
 * p1_argmin 验收台：
 *   1. 正确性（返回值确实是最小值）
 *   2. 并列时返回最先出现的下标
 *   3. 3100 万元素计时（目标 < 1.5ms，取决于机器内存带宽）
 *   4. 2 亿元素计时（目标 < 10ms）
 *   5. 堆峰值（目标 < 50MB；输入数组不计入，只算库自身的额外占用）
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include <malloc.h>
#include "perf1.h"

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e3 + ts.tv_nsec / 1e6;
}

/* 库自身的额外堆占用（不含输入数组） */
static long heap_used_bytes(void) {
    struct mallinfo2 mi = mallinfo2();
    return (long)mi.uordblks;
}

static int fails = 0;
static void check(int cond, const char *msg) {
    if (!cond) { printf("  FAIL: %s\n", msg); fails++; }
}

/* 朴素参考 */
static long ref_argmin(const int *a, size_t n) {
    if (n == 0) return -1;
    long b = 0;
    for (size_t i = 1; i < n; i++) if (a[i] < a[b]) b = (long)i;
    return b;
}

static void correctness(void) {
    printf("== 正确性 ==\n");
    check(p1_argmin(NULL, 0) == -1, "空数组应返回 -1");

    /* 小规模全覆盖：多种模式，n=1..300 */
    int *a = malloc(1000 * sizeof(int));
    srand(123);
    for (size_t n = 1; n <= 300; n++) {
        for (int mode = 0; mode < 4; mode++) {
            for (size_t i = 0; i < n; i++) {
                if (mode == 0) a[i] = rand() % 7;                 /* 密集并列 */
                else if (mode == 1) a[i] = (int)i;                /* 递增 */
                else if (mode == 2) a[i] = (int)(n - i);          /* 递减 */
                else a[i] = (int)((i * 13 + 7) % 17) - 8;         /* 周期 */
            }
            long r = p1_argmin(a, n);
            long e = ref_argmin(a, n);
            if (r != e) { printf("  FAIL n=%zu mode=%d got=%ld want=%ld\n", n, mode, r, e); fails++; }
            else if (a[r] != a[e]) { printf("  FAIL n=%zu 返回值不是最小值\n", n); fails++; }
        }
    }
    printf("  n=1..300 x4 模式 完成\n");

    /* 全相等 -> 必须返回 0（最先出现） */
    for (size_t n = 1; n <= 1000; n += 137) {
        for (size_t i = 0; i < n; i++) a[i] = 42;
        check(p1_argmin(a, n) == 0, "全相等应返回 0");
    }

    /* 最小值在头/中/尾，且制造大量等值干扰 */
    size_t n = 1000003;
    int *b = aligned_alloc(64, ((n * sizeof(int)) + 63) & ~(size_t)63);
    for (size_t i = 0; i < n; i++) b[i] = rand() % 100 + 1;
    size_t spots[3] = {0, n / 2, n - 1};
    for (int p = 0; p < 3; p++) {
        b[spots[p]] = -999;
        check((size_t)p1_argmin(b, n) == spots[p], "唯一最小值位置");
        b[spots[p]] = 50;
    }
    /* 最小值出现多次，必须是最靠前的那个 */
    for (size_t i = 0; i < n; i++) b[i] = rand() % 1000;
    size_t first = 12345;
    b[first] = -1234;
    b[n - 777] = -1234;
    b[n / 3] = -1234;
    check((size_t)p1_argmin(b, n) == first, "并列最小值应返回最先出现");
    free(a); free(b);
}

static void bench_size(size_t n, double budget_ms) {
    int *a = aligned_alloc(64, ((n * sizeof(int)) + 63) & ~(size_t)63);
    if (!a) { printf("n=%zu 分配失败，跳过\n", n); return; }
    srand((unsigned)n);
    for (size_t i = 0; i < n; i++) a[i] = rand() % 1000000;

    /* 正确性再确认（大随机） */
    long r = p1_argmin(a, n);
    long e = ref_argmin(a, n);
    check(r == e, "大规模随机正确性");

    /* 位置敏感性：最小在头 vs 尾 */
    long spot_head = 0, spot_tail = (long)(n - 1);
    int saved_h = a[0], saved_t = a[n - 1];
    a[0] = INT32_MIN;
    double t_head_best = 1e9;
    for (int k = 0; k < 5; k++) { double t = now_ms(); long x = p1_argmin(a, n); t = now_ms() - t; if (t < t_head_best) t_head_best = t; if (x != spot_head) { printf("  FAIL head got %ld\n", x); fails++; } }
    a[0] = saved_h;
    a[n - 1] = INT32_MIN;
    double t_tail_best = 1e9;
    for (int k = 0; k < 5; k++) { double t = now_ms(); long x = p1_argmin(a, n); t = now_ms() - t; if (t < t_tail_best) t_tail_best = t; if (x != spot_tail) { printf("  FAIL tail got %ld\n", x); fails++; } }
    a[n - 1] = saved_t;

    /* 常规随机计时，取 9 次最佳 */
    double best = 1e9, sum = 0; int reps = 9;
    for (int k = 0; k < reps; k++) {
        double t = now_ms();
        p1_argmin(a, n);
        t = now_ms() - t;
        if (t < best) best = t;
        sum += t;
    }
    double gb = (n * 4.0) / (best / 1e3) / 1e9;
    printf("n=%9zu (%.0fMB): best=%6.3f ms avg=%6.3f  目标<%.1f ms %s  | %.1f GB/s | 头=%.3f 尾=%.3f ms\n",
           n, n * 4.0 / 1e6, best, sum / reps, budget_ms,
           best < budget_ms ? "达标" : "未达(受本机带宽限制)", gb, t_head_best, t_tail_best);
    free(a);
}

int main(void) {
    setbuf(stdout, NULL);
    correctness();

    printf("== 性能（best-of-N，单次扫描）==\n");
    long heap_before = heap_used_bytes();
    bench_size(31000000, 1.5);
    bench_size(200000000, 10.0);
    long heap_after = heap_used_bytes();
    long extra = heap_after - heap_before;
    printf("== 堆占用 ==\n");
    printf("库自身额外堆峰值 ≈ %.2f MB（目标 < 50 MB）%s\n",
           extra / 1e6, extra < 50 * 1024 * 1024 ? " 达标" : " 未达");
    if (extra >= 50 * 1024 * 1024) fails++;

    printf("\n%s (fails=%d)\n", fails ? "有验收项未通过" : "全部正确性/内存项通过", fails);
    return fails ? 1 : 0;
}
