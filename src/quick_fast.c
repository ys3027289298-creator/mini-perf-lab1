/*
 * quick_fast.c —— 原地、零堆分配、带最坏情况兜底的生产级 Introsort。
 *
 * 服务端批处理路径的快排内核，替换教学版 p1_quick_sort（每层 malloc
 * 两块 n 等大数组的旧实现，见 perf1.c 里保留的 p1_quick_sort_naive）。
 *
 * 算法组成：
 *   - 中位三选 pivot（a[lo] / a[mid] / a[hi-1] 的中位数）：已升序与完全
 *     逆序输入都落在均衡分割，避免“第二遍排已排序数据”时退化成 O(n^2)；
 *   - Hoare 双侧分区，相等元素也参与交换，重复值多的输入不会把分割压偏；
 *   - 小区间（<= QF_INSERTION_CUTOFF）转插入排序，压低常数；
 *   - 小侧递归、大侧尾循环，递归栈深 O(log n)；
 *   - Introsort 兜底：分区深度超过 2*ceil(log2(n)) 时当前区间改原地堆排，
 *     保证任意输入最坏 O(n log n)。
 *
 * 整个文件不调用 malloc/calloc/realloc/free，tests/heap_check_quick.c
 * 的 malloc 插桩可直接断言排序相位 0 次堆分配。
 */
#include "quick_fast.h"

#define QF_INSERTION_CUTOFF 20u

static inline void qf_swap(int *x, int *y) {
    int t = *x;
    *x = *y;
    *y = t;
}

const char *qf_engine_name(void) {
    return "quick-introsort-med3-hoare-v2";
}

/* ---- 小区间插入排序：对 [lo, hi) 就地排非降序 ---- */
static void qf_insertion_sort(int *a, size_t lo, size_t hi) {
    for (size_t i = lo + 1; i < hi; i++) {
        int v = a[i];
        size_t j = i;
        while (j > lo && a[j - 1] > v) {
            a[j] = a[j - 1];
            j--;
        }
        a[j] = v;
    }
}

/* ---- 堆排兜底（Introsort 的 heapsort 分支），区间 [lo, lo+n) ---- */
static void qf_sift_down(int *a, size_t lo, size_t n, size_t i) {
    for (;;) {
        size_t l = 2 * i + 1;
        size_t r = l + 1;
        size_t m = i;
        if (l < n && a[lo + l] > a[lo + m]) m = l;
        if (r < n && a[lo + r] > a[lo + m]) m = r;
        if (m == i) return;
        qf_swap(&a[lo + i], &a[lo + m]);
        i = m;
    }
}

static void qf_heapsort_range(int *a, size_t lo, size_t n) {
    if (n < 2) return;
    for (size_t i = n / 2; i > 0; i--) qf_sift_down(a, lo, n, i - 1);
    for (size_t end = n; end > 1; end--) {
        qf_swap(&a[lo], &a[lo + end - 1]);
        qf_sift_down(a, lo, end - 1, 0);
    }
}

/* 三个值的中位数（只读数，不交换候选位置，避免污染端点）。 */
static inline int qf_median3(int x, int y, int z) {
    if (x <= y) {
        if (y <= z) return y;          /* x <= y <= z */
        if (x <= z) return z;          /* x <= z <  y */
        return x;                      /* z <  x <= y */
    } else {
        if (x <= z) return x;          /* y <  x <= z */
        if (y <= z) return z;          /* y <= z <  x */
        return y;                      /* z <  y <  x */
    }
}

/*
 * Hoare 分区：返回分界下标 s，使得递归区间为 [lo, s+1) 与 [s+1, hi)。
 * pivot 取自数组元素，因此两侧扫描一定能在相等值处停下，不会越界。
 */
static size_t qf_partition(int *a, size_t lo, size_t hi, int pivot) {
    size_t i = lo;
    size_t j = hi - 1;
    for (;;) {
        while (a[i] < pivot) i++;
        while (a[j] > pivot) j--;
        if (i >= j) return j;
        qf_swap(&a[i], &a[j]);
        i++;
        j--;
    }
}

static void qf_rec(int *a, size_t lo, size_t hi,
                   unsigned depth, unsigned depth_limit) {
    while (hi - lo > QF_INSERTION_CUTOFF) {
        if (depth >= depth_limit) {
            qf_heapsort_range(a, lo, hi - lo);
            return;
        }
        depth++;

        size_t n = hi - lo;
        size_t mid = lo + n / 2;
        int pivot = qf_median3(a[lo], a[mid], a[hi - 1]);

        size_t s = qf_partition(a, lo, hi, pivot);
        size_t left_n = s + 1 - lo;
        size_t right_n = hi - (s + 1);

        /* 小侧递归（压栈），大侧尾循环（不增栈深）。 */
        if (left_n <= right_n) {
            qf_rec(a, lo, s + 1, depth, depth_limit);
            lo = s + 1;
        } else {
            qf_rec(a, s + 1, hi, depth, depth_limit);
            hi = s + 1;
        }
    }
    qf_insertion_sort(a, lo, hi);
}

void qf_quick_sort(int *a, size_t n) {
    if (a == NULL || n < 2) return;
    unsigned depth_limit = 0;
    for (size_t t = n; t != 0; t >>= 1) depth_limit++;
    depth_limit *= 2;  /* 2 * ceil(log2(n))：中位三选 + Hoare 远到不了 */
    qf_rec(a, 0, n, 0, depth_limit);
}
