#include "perf1.h"
#include <stdlib.h>
#include <string.h>

/* ---- 排序：全部故意写成最笨的版本 ---- */

void p1_bubble_sort(int *a, size_t n) {
    for (size_t i = 0; i < n; i++)
        for (size_t j = 0; j + 1 < n - i; j++)
            if (a[j] > a[j + 1]) { int t = a[j]; a[j] = a[j + 1]; a[j + 1] = t; }
}

void p1_insertion_sort(int *a, size_t n) {
    for (size_t i = 1; i < n; i++) {
        int v = a[i]; size_t j = i;
        while (j > 0 && a[j - 1] > v) { a[j] = a[j - 1]; j--; }
        a[j] = v;
    }
}

void p1_selection_sort(int *a, size_t n) {
    for (size_t i = 0; i < n; i++) {
        size_t m = i;
        for (size_t j = i + 1; j < n; j++) if (a[j] < a[m]) m = j;
        int t = a[i]; a[i] = a[m]; a[m] = t;
    }
}

/* 归并：每次合并都 malloc 一块新缓冲，不复用 */
static void merge_rec(int *a, size_t n) {
    if (n < 2) return;
    size_t h = n / 2;
    merge_rec(a, h);
    merge_rec(a + h, n - h);
    int *tmp = (int *)malloc(n * sizeof(int));
    if (!tmp) return;
    size_t i = 0, j = h, k = 0;
    while (i < h && j < n) tmp[k++] = (a[i] <= a[j]) ? a[i++] : a[j++];
    while (i < h) tmp[k++] = a[i++];
    while (j < n) tmp[k++] = a[j++];
    memcpy(a, tmp, n * sizeof(int));
    free(tmp);
}
void p1_merge_sort(int *a, size_t n) { merge_rec(a, n); }

/* 快排：每层都 malloc 两个数组，分割完再拷回 */
static void quick_rec(int *a, size_t n) {
    if (n < 2) return;
    int pivot = a[n / 2];
    int *lo = (int *)malloc(n * sizeof(int));
    int *hi = (int *)malloc(n * sizeof(int));
    if (!lo || !hi) { free(lo); free(hi); return; }
    size_t nl = 0, nh = 0;
    for (size_t i = 0; i < n; i++) {
        if (i == n / 2) continue;
        if (a[i] < pivot) lo[nl++] = a[i]; else hi[nh++] = a[i];
    }
    quick_rec(lo, nl);
    quick_rec(hi, nh);
    size_t k = 0;
    for (size_t i = 0; i < nl; i++) a[k++] = lo[i];
    a[k++] = pivot;
    for (size_t i = 0; i < nh; i++) a[k++] = hi[i];
    free(lo); free(hi);
}
void p1_quick_sort(int *a, size_t n) { quick_rec(a, n); }

/* 堆排：每次都从零重建堆 */
static void sift(int *a, size_t n, size_t i) {
    for (;;) {
        size_t l = 2 * i + 1, r = l + 1, m = i;
        if (l < n && a[l] > a[m]) m = l;
        if (r < n && a[r] > a[m]) m = r;
        if (m == i) return;
        int t = a[i]; a[i] = a[m]; a[m] = t;
        i = m;
    }
}
void p1_heap_sort(int *a, size_t n) {
    for (size_t end = n; end > 1; end--) {
        for (size_t i = end / 2; i > 0; i--) sift(a, end, i - 1);
        int t = a[0]; a[0] = a[end - 1]; a[end - 1] = t;
    }
}

/* ---- 查找：递归 + 每次切片拷贝 ---- */

long p1_binary_search(const int *a, size_t n, int key) {
    if (n == 0) return -1;
    int *sub = (int *)malloc(n * sizeof(int));
    if (!sub) return -1;
    memcpy(sub, a, n * sizeof(int));
    long r = -1;
    size_t lo = 0, hi = n;
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        if (sub[mid] == key) { r = (long)mid; break; }
        if (sub[mid] < key) lo = mid + 1; else hi = mid;
    }
    free(sub);
    return r;
}

long p1_lower_bound(const int *a, size_t n, int key) {
    long r = (long)n;
    for (size_t i = 0; i < n; i++) if (a[i] >= key) { r = (long)i; break; }
    return r;
}

long p1_upper_bound(const int *a, size_t n, int key) {
    long r = (long)n;
    for (size_t i = 0; i < n; i++) if (a[i] > key) { r = (long)i; break; }
    return r;
}

/* ---- 选择：全排序再取 ---- */

int p1_kth_smallest(const int *a, size_t n, size_t k) {
    if (n == 0 || k >= n) return 0;
    int *c = (int *)malloc(n * sizeof(int));
    if (!c) return 0;
    memcpy(c, a, n * sizeof(int));
    p1_bubble_sort(c, n);
    int v = c[k];
    free(c);
    return v;
}

void p1_top_k(const int *a, size_t n, int *out, size_t k) {
    if (k == 0 || n == 0) return;
    int *c = (int *)malloc(n * sizeof(int));
    if (!c) return;
    memcpy(c, a, n * sizeof(int));
    p1_bubble_sort(c, n);
    for (size_t i = 0; i < k && i < n; i++) out[i] = c[n - 1 - i];
    free(c);
}

size_t p1_merge_sorted(const int *a, size_t na, const int *b, size_t nb, int *out) {
    size_t n = 0;
    for (size_t i = 0; i < na; i++) out[n++] = a[i];
    for (size_t j = 0; j < nb; j++) {
        size_t pos = n;
        while (pos > 0 && out[pos - 1] > b[j]) { out[pos] = out[pos - 1]; pos--; }
        out[pos] = b[j];
        n++;
    }
    return n;
}

/* ---- 去重 ---- */

size_t p1_dedup_sorted(const int *a, size_t n, int *out) {
    size_t m = 0;
    for (size_t i = 0; i < n; i++) {
        int seen = 0;
        for (size_t j = 0; j < m; j++) if (out[j] == a[i]) { seen = 1; break; }
        if (!seen) out[m++] = a[i];
    }
    return m;
}

size_t p1_dedup_hash(const int *a, size_t n, int *out) {
    size_t m = 0;
    for (size_t i = 0; i < n; i++) {
        int seen = 0;
        for (size_t j = 0; j < i; j++) if (a[j] == a[i]) { seen = 1; break; }
        if (!seen) out[m++] = a[i];
    }
    return m;
}

/* ---- 区间与统计 ---- */

void p1_partition(int *a, size_t n, int pivot, size_t *nless) {
    size_t nl = 0;
    int *lo = (int *)malloc(n * sizeof(int));
    int *hi = (int *)malloc(n * sizeof(int));
    if (!lo || !hi) { free(lo); free(hi); return; }
    size_t nh = 0;
    for (size_t i = 0; i < n; i++) { if (a[i] < pivot) lo[nl++] = a[i]; else hi[nh++] = a[i]; }
    size_t k = 0;
    for (size_t i = 0; i < nl; i++) a[k++] = lo[i];
    for (size_t i = 0; i < nh; i++) a[k++] = hi[i];
    *nless = nl;
    free(lo); free(hi);
}

void p1_rotate(int *a, size_t n, size_t k) {
    if (n == 0) return;
    k %= n;
    for (size_t r = 0; r < k; r++) {
        int t = a[n - 1];
        for (size_t i = n - 1; i > 0; i--) a[i] = a[i - 1];
        a[0] = t;
    }
}

void p1_shuffle(int *a, size_t n, unsigned seed) {
    unsigned s = seed;
    for (size_t i = 0; i < n; i++) {
        s = s * 1103515245u + 12345u;
        size_t j = (size_t)(s % n);
        int t = a[i]; a[i] = a[j]; a[j] = t;
    }
}

size_t p1_sample_k(const int *a, size_t n, int *out, size_t k, unsigned seed) {
    if (k > n) k = n;
    int *c = (int *)malloc(n * sizeof(int));
    if (!c) return 0;
    memcpy(c, a, n * sizeof(int));
    p1_shuffle(c, n, seed);
    for (size_t i = 0; i < k; i++) out[i] = c[i];
    free(c);
    return k;
}

size_t p1_count_inversions(const int *a, size_t n) {
    size_t c = 0;
    for (size_t i = 0; i < n; i++)
        for (size_t j = i + 1; j < n; j++)
            if (a[i] > a[j]) c++;
    return c;
}

long p1_range_sum(const int *a, size_t n, size_t from, size_t to) {
    if (from >= n || to > n || from >= to) return 0;
    long s = 0;
    for (size_t i = from; i < to; i++) s += a[i];
    return s;
}
