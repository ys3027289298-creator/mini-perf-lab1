#include "p1_fast.h"
#include <stdint.h>
#include <string.h>

/* ===================== 原地 introsort（零堆分配） ===================== */

static void insertion_sort_seg(int *a, size_t lo, size_t hi) {
    for (size_t i = lo + 1; i <= hi; i++) {
        int v = a[i];
        size_t j = i;
        while (j > lo && a[j - 1] > v) { a[j] = a[j - 1]; j--; }
        a[j] = v;
    }
}

/* 最大堆下沉：段 a[lo..end]，除 root 外满足堆性质。
 * 堆内用相对下标 k，实际元素在 a[lo+k]，避免 lo 偏移导致子节点定位错误。 */
static void sift_down(int *a, size_t lo, size_t end, size_t root_rel) {
    int v = a[lo + root_rel];
    size_t k = root_rel;
    size_t n = end - lo + 1;
    for (;;) {
        size_t l = 2 * k + 1;
        if (l >= n) break;
        size_t r = l + 1;
        size_t m = l;
        if (r < n && a[lo + r] > a[lo + l]) m = r;
        if (a[lo + m] <= v) break;
        a[lo + k] = a[lo + m];
        k = m;
    }
    a[lo + k] = v;
}

static void heapsort_seg(int *a, size_t lo, size_t hi) {
    size_t n = hi - lo + 1;
    /* 建最大堆：从最后一个非叶节点向上 */
    for (size_t k = n / 2; k-- > 0;)
        sift_down(a, lo, hi, k);
    for (size_t end = hi; end > lo; end--) {
        int t = a[lo]; a[lo] = a[end]; a[end] = t;
        sift_down(a, lo, end - 1, 0);
    }
}

/* 三数取中，仅返回枢轴值，不移动元素。 */
static int median3(const int *a, long lo, long hi) {
    long mid = lo + (hi - lo) / 2;
    int x = a[lo], y = a[mid], z = a[hi];
    if (x > y) { int t = x; x = y; y = t; }
    if (x > z) { int t = x; x = z; z = t; }
    if (y > z) { int t = y; y = z; z = t; }
    return y;
}

#define INSERTION_CUTOFF 24u

static void intro_rec(int *a, long lo, long hi, unsigned depth) {
    while (hi - lo + 1 >= (long)INSERTION_CUTOFF) {
        if (depth == 0) { heapsort_seg(a, (size_t)lo, (size_t)hi); return; }
        depth--;
        int pivot = median3(a, lo, hi);
        /* 标准 Dutch-flag 三向分区，闭区间 [lo,hi]，有符号索引无下溢：
         * [lo,lt)<pivot, [lt,i)==pivot, (gt,hi]>pivot。 */
        long lt = lo, i = lo, gt = hi;
        while (i <= gt) {
            if (a[i] < pivot) {
                int t = a[lt]; a[lt] = a[i]; a[i] = t;
                lt++; i++;
            } else if (a[i] > pivot) {
                int t = a[i]; a[i] = a[gt]; a[gt] = t;
                gt--;
            } else {
                i++;
            }
        }
        /* 递归较小的一侧，循环处理较大的一侧，摊薄栈深 */
        long left_len = lt - lo, right_len = hi - gt;
        if (left_len < right_len) {
            if (left_len >= 2) intro_rec(a, lo, lt - 1, depth);
            if (right_len < 2) return;
            lo = gt + 1;
        } else {
            if (right_len >= 2) intro_rec(a, gt + 1, hi, depth);
            if (left_len < 2) return;
            hi = lt - 1;
        }
    }
    insertion_sort_seg(a, (size_t)lo, (size_t)hi);
}

void p1_introsort(int *a, size_t n) {
    if (n < 2) return;
    unsigned depth = 0;
    for (size_t m = n; m > 1; m >>= 1) depth++;
    intro_rec(a, 0, (long)n - 1, depth * 2u);
}

/* ===================== LSD 基数排序（线性，scratch 复用） ===================== */

void p1_radix_sort_fast(int *a, size_t n, int *scratch) {
    if (n < 2 || scratch == NULL) return;

    /* 翻符号位：有符号 int 的数值序 -> 无符号 uint32 的字典序 */
    for (size_t i = 0; i < n; i++) {
        uint32_t k;
        memcpy(&k, &a[i], sizeof k);
        k ^= 0x80000000u;
        memcpy(&a[i], &k, sizeof k);
    }

    size_t hist[256];
    for (int shift = 0; shift < 32; shift += 8) {
        /* 本趟若所有 key 的该字节都为 0，则是恒等排列，直接跳过 */
        int any_nonzero = 0;
        memset(hist, 0, sizeof hist);
        for (size_t i = 0; i < n; i++) {
            uint32_t k;
            memcpy(&k, &a[i], sizeof k);
            unsigned d = (k >> shift) & 0xFFu;
            hist[d]++;
            if (d) any_nonzero = 1;
        }
        if (!any_nonzero) continue;

        /* 前缀和 -> 各桶起始位置，正向散布保证稳定 */
        size_t sum = 0;
        for (int d = 0; d < 256; d++) { size_t c = hist[d]; hist[d] = sum; sum += c; }
        for (size_t i = 0; i < n; i++) {
            uint32_t k;
            memcpy(&k, &a[i], sizeof k);
            unsigned d = (k >> shift) & 0xFFu;
            uint32_t v = k;
            memcpy(&scratch[hist[d]++], &v, sizeof v);
        }
        memcpy(a, scratch, n * sizeof(int));
    }

    /* 翻回原值 */
    for (size_t i = 0; i < n; i++) {
        uint32_t k;
        memcpy(&k, &a[i], sizeof k);
        k ^= 0x80000000u;
        memcpy(&a[i], &k, sizeof k);
    }
}

int p1_fast_is_sorted(const int *a, size_t n) {
    for (size_t i = 1; i < n; i++)
        if (a[i - 1] > a[i]) return 0;
    return 1;
}
