/* -*- coding: utf-8 -*-
 * rotate_fast.c —— 左转批处理的快速内核。
 *
 * 对照基线是 src/perf1.c 里的 p1_left_rotate：它把“首元素搬末尾”这一
 * 单步操作重复 k 遍，每遍都要把 n-1 个元素逐个后移，复杂度 O(n*k)，
 * 且耗时随 k 线性增长。本文件把旋转看成一个置换，用 O(n) 的环移 /
 * 三次反转一次完成，k 只参与一次取模，耗时与位数无关。
 */
#include "rotate_fast.h"

#include <string.h>

/* 反转 a[lo..hi)：半开区间，交换次数约为区间长度的一半。 */
static void reverse_seg(int *a, size_t lo, size_t hi) {
    while (lo < hi) {
        --hi;
        int t = a[lo];
        a[lo] = a[hi];
        a[hi] = t;
        ++lo;
    }
}

static size_t normalize_k(size_t n, size_t k) {
    if (n == 0) return 0;
    return k % n;
}

/* ---------------- 三次反转 ---------------- */

size_t rot_left_reverse(int *a, size_t n, size_t k) {
    if (a == NULL || n <= 1) return normalize_k(n, k);
    k = k % n;
    if (k == 0) return 0; /* 转零位 / 转整圈：一个位置都不动 */
    reverse_seg(a, 0, k);
    reverse_seg(a, k, n);
    reverse_seg(a, 0, n);
    return k;
}

size_t rot_right_reverse(int *a, size_t n, size_t k) {
    if (a == NULL || n <= 1) return normalize_k(n, k);
    k = k % n;
    if (k == 0) return 0;
    /* 右转 k == 左转 n-k；三段反转的切分点相应改变 */
    reverse_seg(a, 0, n - k);
    reverse_seg(a, n - k, n);
    reverse_seg(a, 0, n);
    return k;
}

/* ---------------- gcd 环移 ---------------- */

static size_t gcd_size(size_t a, size_t b) {
    while (b != 0) { size_t t = a % b; a = b; b = t; }
    return a;
}

/*
 * 左转 k 的位置映射：原下标 j 的元素最终落到 (j - k) mod n；
 * 等价地，沿 j -> (j + k) mod n 的环把 a[next] 搬到 a[j]。
 * 置换共有 gcd(n,k) 个环，每个元素恰好被写一次（环首用临时值收尾）。
 * 因为 0 <= j,k < n，j+k < 2n，回绕只需一次减法，避免热循环里的除法。
 */
size_t rot_left_cycle(int *a, size_t n, size_t k) {
    if (a == NULL || n <= 1) return normalize_k(n, k);
    k = k % n;
    if (k == 0) return 0;
    size_t g = gcd_size(n, k);
    for (size_t s = 0; s < g; ++s) {
        int tmp = a[s];
        size_t j = s;
        for (;;) {
            size_t next = j + k;
            if (next >= n) next -= n;
            if (next == s) break;
            a[j] = a[next];
            j = next;
        }
        a[j] = tmp;
    }
    return k;
}

size_t rot_right_cycle(int *a, size_t n, size_t k) {
    if (a == NULL || n <= 1) return normalize_k(n, k);
    k = k % n;
    if (k == 0) return 0;
    /* 右转 k 等价于左转 n-k，直接复用同一经过验证的环移内核。 */
    return rot_left_cycle(a, n, n - k);
}

/* ---------------- 默认入口与整块拷贝 ---------------- */

size_t rot_left_fast(int *a, size_t n, size_t k) {
    return rot_left_cycle(a, n, k);
}

size_t rot_right_fast(int *a, size_t n, size_t k) {
    return rot_right_cycle(a, n, k);
}

size_t rot_left_copy(const int *in, int *out, size_t n, size_t k) {
    if (in == NULL || out == NULL || n == 0) return normalize_k(n, k);
    k = k % n;
    if (k == 0) {
        memcpy(out, in, n * sizeof(int)); /* 恒等也要产出完整输出 */
        return 0;
    }
    /* 左转 k：out = in[k..n) ++ in[0..k)，两次整块 memcpy。 */
    memcpy(out, in + k, (n - k) * sizeof(int));
    memcpy(out + (n - k), in, k * sizeof(int));
    return k;
}

const char *rot_engine_name(void) {
    return "rotate-cycle-gcd-v1";
}
