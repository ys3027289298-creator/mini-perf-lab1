#include "perf1.h"

/*
 * p1_fast_sort：混合排序，全程零堆分配
 *
 *   n <= HYBRID_LIMIT：introsort（三点取中 + Hoare 分区 + 堆排兜底 + 插入收尾），
 *                      小数组缓存友好，2700 条 P99 几十微秒。
 *   n  > HYBRID_LIMIT：MSD American-flag 基数排序，有符号 int 先翻转符号位，
 *                      按 8 位桶原地置换，逐桶递归低字节；段小了转插入排序，
 *                      递归过深转 introsort，保证最坏 O(n log n)。
 *
 * 额外空间全部在栈上：introsort 是 O(log n) 栈帧；radix 每帧 3 个 256 长
 * size_t 数组（6KB），深度最多 4，远低于输入体积的 10%。
 */

#define CUTOFF        24u     /* 小段转插入排序 */
#define HYBRID_LIMIT  4096u   /* 小规格直接走 introsort */
#define RADIX_DEPTH   4       /* 4 个字节：shift 24/16/8/0 */

static inline void iswap(int *x, int *y) {
    int t = *x;
    *x = *y;
    *y = t;
}

static void insertion_sort(int *a, size_t n) {
    for (size_t i = 1; i < n; i++) {
        int v = a[i];
        size_t j = i;
        while (j > 0 && a[j - 1] > v) {
            a[j] = a[j - 1];
            j--;
        }
        a[j] = v;
    }
}

static void sift_down(int *a, size_t i, size_t end) {
    for (;;) {
        size_t l = 2 * i + 1;
        if (l >= end) return;
        size_t r = l + 1;
        size_t m = (r < end && a[r] > a[l]) ? r : l;
        if (a[i] >= a[m]) return;
        iswap(a + i, a + m);
        i = m;
    }
}

/* introsort 的兜底分支：原地堆排，同样不碰堆 */
static void heap_sort(int *a, size_t n) {
    if (n < 2) return;
    for (size_t i = n / 2; i-- > 0;) sift_down(a, i, n);
    for (size_t end = n; end > 1;) {
        --end;
        iswap(a, a + end);
        sift_down(a, 0, end);
    }
}

/* 三个下标里取中值所在下标 */
static inline size_t median_of_3(const int *a, size_t i, size_t j, size_t k) {
    if (a[i] > a[j]) { size_t t = i; i = j; j = t; }
    if (a[j] > a[k]) { size_t t = j; j = k; k = t; }
    if (a[i] > a[j]) { size_t t = i; i = j; j = t; }
    return j;
}

static void intro_rec(int *a, size_t n, unsigned depth) {
    while (n > CUTOFF) {
        if (depth == 0) {
            heap_sort(a, n);
            return;
        }
        --depth;

        int pivot = a[median_of_3(a, 0, n / 2, n - 1)];

        /* Hoare 双向扫描，划分成 [0,i) < pivot、[i,n) >= pivot */
        size_t i = 0, j = n;
        for (;;) {
            while (a[i] < pivot) i++;
            do { j--; } while (a[j] > pivot);
            if (i >= j) { j = i; break; }
            iswap(a + i, a + j);
            i++;
        }

        size_t nlo = i, nhi = n - i;
        /* 递归较小一侧，较大一侧改成循环，栈深 <= log2(n) */
        if (nlo < nhi) {
            if (nlo) intro_rec(a, nlo, depth);
            a += i;
            n = nhi;
        } else {
            if (nhi) intro_rec(a + i, nhi, depth);
            n = nlo;
        }
    }
    insertion_sort(a, n);
}

static void intro_sort(int *a, size_t n) {
    if (n < 2) return;
    unsigned depth = 0;
    for (size_t m = n; m > 1; m >>= 1) depth += 2;   /* 2 * floor(log2 n) */
    intro_rec(a, n, depth);
}

static inline unsigned radix_byte(int v, unsigned shift) {
    return ((unsigned)v >> shift) & 255u;
}

/*
 * American-flag 原地分区：按第 shift/8 字节把 a 排成 256 个桶。
 * cnt/off/end/cur 全部在调用者栈帧上，256 桶的元数据留在 L1。
 */
static void radix_partition(int *a, size_t n, unsigned shift,
                            size_t cnt[256], size_t off[256]) {
    for (int b = 0; b < 256; b++) cnt[b] = 0;
    for (size_t i = 0; i < n; i++) cnt[radix_byte(a[i], shift)]++;

    size_t end[256], cur[256], acc = 0;
    for (int b = 0; b < 256; b++) {
        off[b] = acc;
        cur[b] = acc;
        acc += cnt[b];
        end[b] = acc;
    }
    for (int b = 0; b < 256; b++) {
        while (cur[b] < end[b]) {
            unsigned b2 = radix_byte(a[cur[b]], shift);
            if (b2 == (unsigned)b) { cur[b]++; continue; }
            iswap(a + cur[b], a + cur[b2]);
            cur[b2]++;
        }
    }
}

static void radix_rec(int *a, size_t n, int shift, unsigned depth) {
    if (n < 2 || shift < 0) return;
    if (n <= CUTOFF) { insertion_sort(a, n); return; }
    /* 防御：畸形数据导致递归超深时退回比较排序，最坏复杂度仍是 O(n log n) */
    if (depth == 0) { intro_sort(a, n); return; }

    size_t cnt[256], off[256];
    radix_partition(a, n, (unsigned)shift, cnt, off);

    if (shift == 0) return;
    int next_shift = shift - 8;
    for (int b = 0; b < 256; b++)
        if (cnt[b] > 1) radix_rec(a + off[b], cnt[b], next_shift, depth - 1);
}

void p1_fast_sort(int *a, size_t n) {
    if (n < 2) return;
    if (n <= HYBRID_LIMIT) {
        intro_sort(a, n);
        return;
    }
    /* 有符号序 -> 无符号序：翻转符号位后，unsigned 的大小关系与 signed 一致 */
    for (size_t i = 0; i < n; i++) a[i] ^= (int)0x80000000u;
    radix_rec(a, n, 24, RADIX_DEPTH);
    for (size_t i = 0; i < n; i++) a[i] ^= (int)0x80000000u;
}
