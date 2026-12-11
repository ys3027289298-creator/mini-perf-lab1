/*
 * 内核级测试：#include 源码以直接驱动三条静态路径（AVX-512 / AVX2 / 标量），
 * 确保运行时分派到任意一条时结果都正确。仅在支持对应 ISA 的机器上验证该路径。
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include "argmin_opt.c"

static long ref_argmin(const int *a, size_t n) {
    if (n == 0) return -1;
    long b = 0;
    for (size_t i = 1; i < n; i++) if (a[i] < a[b]) b = (long)i;
    return b;
}

static int fails = 0;

typedef long (*kernel_fn)(const int *, size_t);

static void exercise(const char *name, kernel_fn fn) {
    printf("== 路径 %s ==\n", name);
    /* 边界：空 */
    if (fn(NULL, 0) != -1) { printf("  FAIL 空数组\n"); fails++; }

    /* n=1..200，4 种数据模式，含大量并列 */
    int *a = malloc(200 * sizeof(int));
    for (size_t n = 1; n <= 200; n++) {
        for (int mode = 0; mode < 4; mode++) {
            for (size_t i = 0; i < n; i++) {
                if (mode == 0) a[i] = rand() % 5;
                else if (mode == 1) a[i] = (int)i;
                else if (mode == 2) a[i] = (int)(n - i);
                else a[i] = (int)((i * 7 + 3) % 11) - 5;
            }
            long got = fn(a, n), want = ref_argmin(a, n);
            if (got != want || a[got] != a[want]) {
                printf("  FAIL n=%zu mode=%d got=%ld want=%ld\n", n, mode, got, want);
                fails++;
            }
        }
    }
    free(a);

    /* 大块：覆盖主循环 + 16/32 边界 + 掩码尾的所有余数，密集并列 */
    size_t big = 200003;
    int *b = aligned_alloc(64, ((big * sizeof(int)) + 63) & ~(size_t)63);
    for (size_t n = big - 70; n <= big; n++) {
        for (size_t i = 0; i < n; i++) b[i] = (int)(i % 3);   /* 极密集并列，0 反复出现 */
        long got = fn(b, n), want = ref_argmin(b, n);
        if (got != want) { printf("  FAIL big-tie n=%zu got=%ld want=%ld\n", n, got, want); fails++; }
    }
    /* 全相等 -> 0 */
    for (size_t i = 0; i < big; i++) b[i] = 9;
    if (fn(b, big) != 0) { printf("  FAIL 全相等\n"); fails++; }
    /* 唯一最小在头/中/尾，跨过 32 倍数边界的多个尾余数 */
    size_t spots[5] = {0, 1, big / 2, big - 2, big - 1};
    for (int p = 0; p < 5; p++) {
        for (size_t i = 0; i < big; i++) b[i] = 100 + (int)(i % 7);
        b[spots[p]] = -50;
        if (fn(b, big) != (long)spots[p]) { printf("  FAIL min@%zu\n", spots[p]); fails++; }
    }
    /* 并列最小，最靠前者在很靠前、其余散布到尾 */
    for (size_t i = 0; i < big; i++) b[i] = 1000;
    b[3] = -7; b[big / 2] = -7; b[big - 1] = -7;
    if (fn(b, big) != 3) { printf("  FAIL 并列取最先\n"); fails++; }
    free(b);
    printf("  %s 完成\n", name);
}

int main(void) {
    srand(7);
    unsigned f = cpu_features();
    printf("cpuid features = 0x%x\n", f);

    exercise("scalar", argmin_scalar);
    if (f & 2u) exercise("avx2", argmin_avx2_chunk);
    else printf("(本机无 AVX2，跳过)\n");
    if ((f & 0x3eu) == 0x3eu) exercise("avx512", argmin_avx512_chunk);
    else printf("(本机无完整 AVX-512，跳过)\n");

    printf("\n%s (fails=%d)\n", fails ? "有失败" : "三路径全部通过", fails);
    return fails ? 1 : 0;
}
