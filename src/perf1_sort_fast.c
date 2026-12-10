#include "perf1_sort_fast.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/*
 * 内核：base-256 LSD 基数排序 + 有界分块 + 缓冲归并。
 *
 * 为什么是这个组合：
 *   - LSD 基数排序对 32 位 int 固定 4 趟、线性时间，顺序读写、缓存友好，
 *     是 16 万元素档能进 2ms 的关键；比较类 O(n log n) 在这档要慢一个量级。
 *   - 朴素 LSD 需要一块与输入等大的 scratch（16 万 * 4B = 625 KiB），
 *     超出 500 KiB 堆预算。这里把超过缓冲的输入递归切成每个都不超过缓冲
 *     容量的块，块内各跑 LSD，再自底向上成对归并，使同一块 scratch 被
 *     所有阶段复用，工作内存被钉死在 SORT_FAST_SCRATCH_CAP 个 int。
 *   - 归并把左段暂存进 scratch，再与留在原数组的右段流式合并，只需 O(左段)
 *     额外空间，且写指针恒不越过右段未读位置（见 merge_buffered 的不变量）。
 *   - 符号位翻转让有符号 int 的数值序等价于无符号 uint32 的字典序，
 *     从而统一处理负数；翻转只在入口/出口各做一次。
 */

/* ---------------- LSD 基数排序（单块，scratch 容量 >= n） ---------------- */

static void lsd_block(int *a, size_t n, int *scratch) {
    if (n < 2) return;
    int *src = a, *dst = scratch;
    for (int pass = 0; pass < 4; pass++) {
        int shift = pass * 8;
        size_t hist[256];
        memset(hist, 0, sizeof hist);
        for (size_t i = 0; i < n; i++)
            hist[((unsigned)src[i] >> shift) & 0xFFu]++;
        /* 前缀和 -> 各桶起始位置；正向散布保证稳定 */
        size_t sum = 0;
        for (int d = 0; d < 256; d++) {
            size_t c = hist[d];
            hist[d] = sum;
            sum += c;
        }
        for (size_t i = 0; i < n; i++) {
            unsigned d = ((unsigned)src[i] >> shift) & 0xFFu;
            dst[hist[d]++] = src[i];
        }
        int *t = src;
        src = dst;
        dst = t;
    }
    /* 4 趟为偶数，正常情况下 src 已指回 a；保险起见按指针判定再拷回 */
    if (src != a) memcpy(a, src, n * sizeof(int));
}

/*
 * 缓冲归并：相邻且各自升序的两段 a[0,m) 与 a[m,n)，合并到 a[0,n)。
 * 前置条件：m <= cap（左段必须能整块放进 scratch）。
 *
 * 安全性不变量：左段先复制到独立的 scratch；右段始终留在 a[m,n)。
 * 写出位置 wi 满足  wi = li + (ri - m) <= m + (ri - m) = ri，
 * 即写指针永不越过右段下一个待读位置 a[ri]，故右段在被读之前不会被覆盖。
 */
static void merge_buffered(int *a, size_t m, size_t n, int *scratch) {
    if (m == 0 || m == n) return;
    memcpy(scratch, a, m * sizeof(int));       /* 暂存左段 */
    size_t li = 0, ri = m, wi = 0;
    while (li < m && ri < n) {
        if ((unsigned)scratch[li] <= (unsigned)a[ri])
            a[wi++] = scratch[li++];
        else
            a[wi++] = a[ri++];
    }
    while (li < m) a[wi++] = scratch[li++];
    /* 右段剩余本就位于 a 的尾部，无需搬运 */
}

/*
 * 递归分块：叶子块都不超过 cap，块内跑 LSD；随后成对缓冲归并。
 * 归并时左段是一个已完成的子结果，其长度在该层 <= cap（见切分方式），
 * 因此同一块 scratch 可同时服务于 LSD 与归并，工作内存有界。
 */
static void sort_rec(int *a, size_t n, int *scratch, size_t cap) {
    if (n <= cap) {
        lsd_block(a, n, scratch);
        return;
    }
    /* 取不超过 cap 的中点，保证左段 m <= cap；右段继续递归切到 <= cap */
    size_t m = n / 2;
    if (m > cap) m = cap;
    sort_rec(a, m, scratch, cap);
    sort_rec(a + m, n - m, scratch, cap);
    merge_buffered(a, m, n, scratch);
}

/* ----------------------------- 公共入口 --------------------------------- */

static int cmp_int(const void *x, const void *y) {
    int u = *(const int *)x, v = *(const int *)y;
    return (u > v) - (u < v);
}

void p1_sort_fast_with(int *a, size_t n, int *scratch, size_t cap) {
    if (n < 2 || cap == 0) return;

    /* 有符号数值序 -> 无符号字典序 */
    for (size_t i = 0; i < n; i++) a[i] ^= (int)0x80000000;

    sort_rec(a, n, scratch, cap);

    /* 翻回有符号值 */
    for (size_t i = 0; i < n; i++) a[i] ^= (int)0x80000000;
}

void p1_sort_fast(int *a, size_t n) {
    if (n < 2) return;
    size_t need = n < SORT_FAST_SCRATCH_CAP ? n : SORT_FAST_SCRATCH_CAP;
    int *scratch = (int *)malloc(need * sizeof(int));
    if (!scratch) {
        /* 极端情况下分配失败：退化为标准库排序，保证正确性优先于性能。
         * 这是内存耗尽时的兜底路径，不在正常预算内。 */
        qsort(a, n, sizeof(int), cmp_int);
        return;
    }
    p1_sort_fast_with(a, n, scratch, SORT_FAST_SCRATCH_CAP);
    free(scratch);
}

int p1_sort_fast_is_sorted(const int *a, size_t n) {
    for (size_t i = 1; i < n; i++)
        if (a[i - 1] > a[i]) return 0;
    return 1;
}
