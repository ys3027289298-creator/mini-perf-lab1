#include "perf1.h"
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <pthread.h>

/* ---- 三路划分（荷兰国旗）：大数组并行，小数组走经典 Dijkstra ---- */

/* 低于该规模不开线程：线程开销不划算，且 Dijkstra 原地、无额外内存 */
#define P1_DF_PARALLEL_MIN 1000000u
/* 单线程目标块大小：21M 量级约 8~9 线程、42M 量级顶到上限 12 线程 */
#define P1_DF_CHUNK_TARGET 2500000u
/* 线程数上限：实测在 16 逻辑核机器上 12 线程收益最高，再多反而争抢 */
#define P1_DF_MAX_THREADS 12

typedef struct {
    int *src;          /* 输入数组；计数/散写阶段只读，拷回阶段写回 */
    int *dst;          /* 输出缓冲 */
    int pivot;
    size_t lo, hi;     /* 本线程负责的输入区间 [lo, hi) */
    size_t c0, c1;     /* 本区间内 <pivot、==pivot 的个数 */
    size_t w0, w1, w2; /* 本线程在全局三段中的散写起始位 */
} p1_df_job_t;

/* 阶段一：各线程统计本块内 less/equal 的个数（纯顺序读） */
static void *p1_df_count_fn(void *arg) {
    p1_df_job_t *j = (p1_df_job_t *)arg;
    const int *s = j->src;
    int pivot = j->pivot;
    size_t c0 = 0, c1 = 0;
    for (size_t i = j->lo; i < j->hi; i++) {
        c0 += (s[i] < pivot);
        c1 += (s[i] == pivot);
    }
    j->c0 = c0;
    j->c1 = c1;
    return NULL;
}

/* 阶段二：各线程把本块元素散写到全局三段中属于自己的不相交子段 */
static void *p1_df_scatter_fn(void *arg) {
    p1_df_job_t *j = (p1_df_job_t *)arg;
    const int *s = j->src;
    int *d = j->dst;
    int pivot = j->pivot;
    size_t w0 = j->w0, w1 = j->w1, w2 = j->w2;
    for (size_t i = j->lo; i < j->hi; i++) {
        int v = s[i];
        if (v < pivot) d[w0++] = v;
        else if (v == pivot) d[w1++] = v;
        else d[w2++] = v;
    }
    return NULL;
}

/* 阶段三：按块把结果并行拷回原数组（各线程区间不相交） */
static void *p1_df_copy_fn(void *arg) {
    p1_df_job_t *j = (p1_df_job_t *)arg;
    memcpy(j->src + j->lo, j->dst + j->lo, (j->hi - j->lo) * sizeof(int));
    return NULL;
}

static unsigned p1_df_thread_count(size_t n) {
    long cpu = sysconf(_SC_NPROCESSORS_ONLN);
    unsigned max_cpu = (cpu > 0) ? (unsigned)cpu : 1u;
    if (max_cpu > P1_DF_MAX_THREADS) max_cpu = P1_DF_MAX_THREADS;
    unsigned by_size = (unsigned)((n + P1_DF_CHUNK_TARGET - 1) / P1_DF_CHUNK_TARGET);
    if (by_size < 1) by_size = 1;
    return by_size < max_cpu ? by_size : max_cpu;
}

/* 经典 Dijkstra 原地三路划分：无额外内存，小数组与单线程回退路径 */
static void p1_dutch_flag_inplace(int *a, size_t n, int pivot) {
    size_t lo = 0, i = 0, hi = n;
    while (i < hi) {
        if (a[i] < pivot) { int t = a[lo]; a[lo] = a[i]; a[i] = t; lo++; i++; }
        else if (a[i] > pivot) { hi--; int t = a[i]; a[i] = a[hi]; a[hi] = t; }
        else i++;
    }
}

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


/* ================= 第二批 40 个 ================= */

void p1_counting_sort(int *a, size_t n, int lo, int hi) {
    if (n == 0 || hi < lo) return;
    size_t w = (size_t)(hi - lo + 1);
    size_t *c = (size_t *)calloc(w, sizeof(size_t));
    if (!c) return;
    for (size_t i = 0; i < n; i++) c[a[i] - lo]++;
    size_t k = 0;
    for (size_t v = 0; v < w; v++) for (size_t r = 0; r < c[v]; r++) a[k++] = lo + (int)v;
    free(c);
}

/* 基数：每轮都重新 malloc 两个数组 */
void p1_radix_sort(int *a, size_t n) {
    if (n < 2) return;
    int mn = a[0], mx = a[0];
    for (size_t i = 1; i < n; i++) { if (a[i] < mn) mn = a[i]; if (a[i] > mx) mx = a[i]; }
    long long span = (long long)mx - (long long)mn;
    unsigned long long base = 1;
    while ((long long)(span / (long long)base) > 0) {
        int *out = (int *)malloc(n * sizeof(int));
        size_t *cnt = (size_t *)calloc(10, sizeof(size_t));
        if (!out || !cnt) { free(out); free(cnt); break; }
        for (size_t i = 0; i < n; i++) {
            unsigned d = (unsigned)(((long long)a[i] - (long long)mn) / (long long)base % 10);
            cnt[d]++;
        }
        for (int d = 1; d < 10; d++) cnt[d] += cnt[d - 1];
        for (size_t i = n; i-- > 0;) {
            unsigned d = (unsigned)(((long long)a[i] - (long long)mn) / (long long)base % 10);
            out[--cnt[d]] = a[i];
        }
        memcpy(a, out, n * sizeof(int));
        free(out); free(cnt);
        base *= 10;
        if (base > (unsigned long long)span + 1) break;
    }
}

void p1_bucket_sort(int *a, size_t n, int nb, int lo, int hi) {
    if (n < 2 || nb <= 0) return;
    if (hi <= lo) return;
    int **b = (int **)calloc((size_t)nb, sizeof(int *));
    size_t *bc = (size_t *)calloc((size_t)nb, sizeof(size_t));
    if (!b || !bc) { free(b); free(bc); return; }
    for (size_t i = 0; i < n; i++) {
        int t = (int)((long long)(a[i] - lo) * nb / (hi - lo + 1));
        if (t < 0) t = 0;
        if (t >= nb) t = nb - 1;
        b[t] = (int *)realloc(b[t], (bc[t] + 1) * sizeof(int));
        if (!b[t]) break;
        b[t][bc[t]++] = a[i];
    }
    size_t k = 0;
    for (int x = 0; x < nb; x++) {
        for (size_t i = 0; i < bc[x]; i++) a[k++] = b[x][i];
        free(b[x]);
    }
    free(b); free(bc);
    p1_insertion_sort(a, n);
}

void p1_shell_sort(int *a, size_t n) {
    for (size_t gap = n / 2; gap > 0; gap /= 2)
        for (size_t i = gap; i < n; i++) {
            int v = a[i]; size_t j = i;
            while (j >= gap && a[j - gap] > v) { a[j] = a[j - gap]; j -= gap; }
            a[j] = v;
        }
}

void p1_cocktail_sort(int *a, size_t n) {
    size_t lo = 0, hi = n;
    while (lo + 1 < hi) {
        for (size_t i = lo; i + 1 < hi; i++) if (a[i] > a[i + 1]) { int t = a[i]; a[i] = a[i + 1]; a[i + 1] = t; }
        hi--;
        for (size_t i = hi; i > lo; i--) if (a[i - 1] > a[i]) { int t = a[i - 1]; a[i - 1] = a[i]; a[i] = t; }
        lo++;
    }
}

void p1_comb_sort(int *a, size_t n) {
    size_t gap = n;
    int swapped = 1;
    while (gap > 1 || swapped) {
        gap = gap * 10 / 13;
        if (gap == 0) gap = 1;
        swapped = 0;
        for (size_t i = 0; i + gap < n; i++)
            if (a[i] > a[i + gap]) { int t = a[i]; a[i] = a[i + gap]; a[i + gap] = t; swapped = 1; }
    }
}

void p1_gnome_sort(int *a, size_t n) {
    size_t i = 0;
    while (i < n) {
        if (i == 0 || a[i - 1] <= a[i]) i++;
        else { int t = a[i]; a[i] = a[i - 1]; a[i - 1] = t; i--; }
    }
}

void p1_binary_insert_sort(int *a, size_t n) {
    for (size_t i = 1; i < n; i++) {
        int v = a[i];
        size_t lo = 0, hi = i;
        while (lo < hi) { size_t m = lo + (hi - lo) / 2; if (a[m] <= v) lo = m + 1; else hi = m; }
        for (size_t j = i; j > lo; j--) a[j] = a[j - 1];
        a[lo] = v;
    }
}

void p1_pancake_sort(int *a, size_t n) {
    for (size_t cur = n; cur > 1; cur--) {
        size_t mi = 0;
        for (size_t i = 1; i < cur; i++) if (a[i] > a[mi]) mi = i;
        if (mi + 1 == cur) continue;
        for (size_t i = 0, j = mi; i < j; i++, j--) { int t = a[i]; a[i] = a[j]; a[j] = t; }
        for (size_t i = 0, j = cur - 1; i < j; i++, j--) { int t = a[i]; a[i] = a[j]; a[j] = t; }
    }
}

void p1_cycle_sort(int *a, size_t n) {
    for (size_t s = 0; s + 1 < n; s++) {
        int item = a[s];
        size_t pos = s;
        for (size_t i = s + 1; i < n; i++) if (a[i] < item) pos++;
        if (pos == s) continue;
        while (item == a[pos]) pos++;
        int t = a[pos]; a[pos] = item; item = t;
        while (pos != s) {
            pos = s;
            for (size_t i = s + 1; i < n; i++) if (a[i] < item) pos++;
            while (item == a[pos]) pos++;
            t = a[pos]; a[pos] = item; item = t;
        }
    }
}

size_t p1_union_sorted(const int *a, size_t na, const int *b, size_t nb, int *out) {
    size_t i = 0, j = 0, m = 0;
    while (i < na || j < nb) {
        if (j >= nb || (i < na && a[i] < b[j])) out[m++] = a[i++];
        else if (i >= na || b[j] < a[i]) out[m++] = b[j++];
        else { out[m++] = a[i]; i++; j++; }
    }
    return m;
}

size_t p1_intersect_sorted(const int *a, size_t na, const int *b, size_t nb, int *out) {
    size_t i = 0, j = 0, m = 0;
    while (i < na && j < nb) {
        if (a[i] < b[j]) i++;
        else if (b[j] < a[i]) j++;
        else { out[m++] = a[i]; i++; j++; }
    }
    return m;
}

size_t p1_diff_sorted(const int *a, size_t na, const int *b, size_t nb, int *out) {
    size_t i = 0, j = 0, m = 0;
    while (i < na) {
        if (j < nb && b[j] < a[i]) j++;
        else if (j < nb && b[j] == a[i]) { i++; j++; }
        else out[m++] = a[i++];
    }
    return m;
}

size_t p1_symdiff_sorted(const int *a, size_t na, const int *b, size_t nb, int *out) {
    size_t i = 0, j = 0, m = 0;
    while (i < na || j < nb) {
        if (j >= nb || (i < na && a[i] < b[j])) out[m++] = a[i++];
        else if (i >= na || b[j] < a[i]) out[m++] = b[j++];
        else { i++; j++; }
    }
    return m;
}

int p1_is_subset(const int *a, size_t na, const int *b, size_t nb) {
    size_t i = 0, j = 0;
    while (i < na && j < nb) {
        if (a[i] == b[j]) { i++; j++; }
        else if (b[j] < a[i]) j++;
        else return 0;
    }
    return i == na;
}

long p1_interpolation_search(const int *a, size_t n, int key) {
    if (n == 0) return -1;
    size_t lo = 0, hi = n - 1;
    while (lo <= hi && key >= a[lo] && key <= a[hi]) {
        if (a[hi] == a[lo]) return (a[lo] == key) ? (long)lo : -1;
        size_t pos = lo + (size_t)((double)(key - a[lo]) * (double)(hi - lo) / (double)(a[hi] - a[lo]));
        if (pos >= n) break;
        if (a[pos] == key) return (long)pos;
        if (a[pos] < key) lo = pos + 1;
        else { if (pos == 0) break; hi = pos - 1; }
    }
    return -1;
}

long p1_exponential_search(const int *a, size_t n, int key) {
    if (n == 0) return -1;
    if (a[0] == key) return 0;
    size_t b = 1;
    while (b < n && a[b] <= key) b *= 2;
    size_t lo = b / 2, hi = (b < n) ? b : n - 1;
    while (lo <= hi) {
        size_t m = lo + (hi - lo) / 2;
        if (a[m] == key) return (long)m;
        if (a[m] < key) lo = m + 1;
        else { if (m == 0) break; hi = m - 1; }
    }
    return -1;
}

long p1_ternary_search(const int *a, size_t n, int key) {
    size_t lo = 0, hi = n;
    while (hi - lo >= 3) {
        size_t m1 = lo + (hi - lo) / 3, m2 = hi - (hi - lo) / 3;
        if (a[m1] == key) return (long)m1;
        if (a[m2] == key) return (long)m2;
        if (key < a[m1]) hi = m1;
        else if (key > a[m2]) lo = m2 + 1;
        else { lo = m1 + 1; hi = m2; }
    }
    for (size_t i = lo; i < hi && i < n; i++) if (a[i] == key) return (long)i;
    return -1;
}

long p1_first_ge(const int *a, size_t n, int key) {
    for (size_t i = 0; i < n; i++) if (a[i] >= key) return (long)i;
    return -1;
}

long p1_last_le(const int *a, size_t n, int key) {
    long r = -1;
    for (size_t i = 0; i < n; i++) if (a[i] <= key) r = (long)i;
    return r;
}

size_t p1_count_in_range(const int *a, size_t n, int lo, int hi) {
    size_t c = 0;
    for (size_t i = 0; i < n; i++) if (a[i] >= lo && a[i] <= hi) c++;
    return c;
}

long p1_find_peak(const int *a, size_t n) {
    if (n == 0) return -1;
    if (n == 1) return 0;
    if (a[0] >= a[1]) return 0;
    for (size_t i = 1; i + 1 < n; i++) if (a[i] >= a[i - 1] && a[i] >= a[i + 1]) return (long)i;
    if (a[n - 1] >= a[n - 2]) return (long)(n - 1);
    return -1;
}

long p1_find_rotation(const int *a, size_t n) {
    if (n < 2) return 0;
    for (size_t i = 1; i < n; i++) if (a[i] < a[i - 1]) return (long)i;
    return 0;
}

long p1_find_missing(const int *a, size_t n, int lo, int hi) {
    size_t w = (size_t)(hi - lo + 1);
    if (w <= n) return -1;
    unsigned char *seen = (unsigned char *)calloc(w, 1);
    if (!seen) return -1;
    for (size_t i = 0; i < n; i++) {
        if (a[i] >= lo && a[i] <= hi) seen[a[i] - lo] = 1;
    }
    long r = -1;
    for (size_t i = 0; i < w; i++) if (!seen[i]) { r = (long)(lo + (int)i); break; }
    free(seen);
    return r;
}

/* 快速选择：每次复制整个数组再排 */
int p1_quickselect(int *a, size_t n, size_t k) {
    if (n == 0 || k >= n) return 0;
    int *c = (int *)malloc(n * sizeof(int));
    if (!c) return 0;
    memcpy(c, a, n * sizeof(int));
    p1_insertion_sort(c, n);
    int r = c[k];
    free(c);
    return r;
}

int p1_median_of_medians(const int *a, size_t n) {
    if (n == 0) return 0;
    int *c = (int *)malloc(n * sizeof(int));
    if (!c) return 0;
    memcpy(c, a, n * sizeof(int));
    p1_insertion_sort(c, n);
    int r = c[n / 2];
    free(c);
    return r;
}

size_t p1_nth_element(int *a, size_t n, size_t k) {
    if (n == 0 || k >= n) return 0;
    int *c = (int *)malloc(n * sizeof(int));
    if (!c) return 0;
    memcpy(c, a, n * sizeof(int));
    p1_insertion_sort(c, n);
    for (size_t i = 0; i < n; i++) a[i] = c[i];
    free(c);
    return k;
}

void p1_dutch_flag(int *a, size_t n, int pivot) {
    if (n < 2) return;

    unsigned T = p1_df_thread_count(n);
    if (n < P1_DF_PARALLEL_MIN || T < 2) {
        p1_dutch_flag_inplace(a, n, pivot);
        return;
    }

    int *buf = (int *)malloc(n * sizeof(int));
    p1_df_job_t *jobs = (p1_df_job_t *)malloc(T * sizeof(p1_df_job_t));
    pthread_t *th = (pthread_t *)malloc(T * sizeof(pthread_t));
    /* 任一分配失败：退回到不依赖额外内存的原地 Dijkstra，保证正确性优先 */
    if (!buf || !jobs || !th) {
        free(buf); free(jobs); free(th);
        p1_dutch_flag_inplace(a, n, pivot);
        return;
    }

    size_t chunk = (n + T - 1) / T;
    for (unsigned t = 0; t < T; t++) {
        jobs[t].src = a;
        jobs[t].dst = buf;
        jobs[t].pivot = pivot;
        jobs[t].lo = (size_t)t * chunk;
        jobs[t].hi = ((size_t)(t + 1) * chunk < n) ? (size_t)(t + 1) * chunk : n;
        pthread_create(&th[t], NULL, p1_df_count_fn, &jobs[t]);
    }
    for (unsigned t = 0; t < T; t++) pthread_join(th[t], NULL);

    /* 由各块计数求全局三段边界，再做前缀和，给每块划出不相交的写区间 */
    size_t tot0 = 0, tot1 = 0;
    for (unsigned t = 0; t < T; t++) { tot0 += jobs[t].c0; tot1 += jobs[t].c1; }
    size_t base1 = tot0, base2 = tot0 + tot1;
    size_t off0 = 0, off1 = 0, off2 = 0;
    for (unsigned t = 0; t < T; t++) {
        jobs[t].w0 = off0;
        jobs[t].w1 = base1 + off1;
        jobs[t].w2 = base2 + off2;
        size_t span = jobs[t].hi - jobs[t].lo;
        off0 += jobs[t].c0;
        off1 += jobs[t].c1;
        off2 += span - jobs[t].c0 - jobs[t].c1;
    }

    for (unsigned t = 0; t < T; t++)
        pthread_create(&th[t], NULL, p1_df_scatter_fn, &jobs[t]);
    for (unsigned t = 0; t < T; t++) pthread_join(th[t], NULL);

    for (unsigned t = 0; t < T; t++)
        pthread_create(&th[t], NULL, p1_df_copy_fn, &jobs[t]);
    for (unsigned t = 0; t < T; t++) pthread_join(th[t], NULL);

    free(th); free(jobs); free(buf);
}

size_t p1_three_way(int *a, size_t n, int pivot, size_t *nless, size_t *nequal) {
    /* 先计数：一遍顺序读即可拿到边界，也避免再复制整个数组 */
    size_t l = 0, e = 0;
    for (size_t i = 0; i < n; i++) {
        if (a[i] < pivot) l++;
        else if (a[i] == pivot) e++;
    }
    p1_dutch_flag(a, n, pivot);
    if (nless) *nless = l;
    if (nequal) *nequal = e;
    return l + e;
}

int p1_argmin(const int *a, size_t n) {
    if (n == 0) return -1;
    int b = 0;
    for (size_t i = 1; i < n; i++) if (a[i] < a[b]) b = (int)i;
    return b;
}

int p1_argmax(const int *a, size_t n) {
    if (n == 0) return -1;
    int b = 0;
    for (size_t i = 1; i < n; i++) if (a[i] > a[b]) b = (int)i;
    return b;
}

size_t p1_longest_run(const int *a, size_t n, int *value) {
    if (n == 0) return 0;
    size_t best = 1, cur = 1;
    int bv = a[0];
    for (size_t i = 1; i < n; i++) {
        if (a[i] == a[i - 1]) cur++;
        else cur = 1;
        if (cur > best) { best = cur; bv = a[i]; }
    }
    if (value) *value = bv;
    return best;
}

size_t p1_lis_length(const int *a, size_t n) {
    if (n == 0) return 0;
    size_t *d = (size_t *)malloc(n * sizeof(size_t));
    if (!d) return 0;
    size_t best = 0;
    for (size_t i = 0; i < n; i++) {
        d[i] = 1;
        for (size_t j = 0; j < i; j++) if (a[j] < a[i] && d[j] + 1 > d[i]) d[i] = d[j] + 1;
        if (d[i] > best) best = d[i];
    }
    free(d);
    return best;
}

size_t p1_longest_equal_run(const int *a, size_t n) {
    size_t best = 0;
    for (size_t i = 0; i < n; i++) {
        size_t c = 0;
        for (size_t j = i; j < n && a[j] == a[i]; j++) c++;
        if (c > best) best = c;
    }
    return best;
}

int p1_next_permutation(int *a, size_t n) {
    if (n < 2) return 0;
    size_t i = n - 1;
    while (i > 0 && a[i - 1] >= a[i]) i--;
    if (i == 0) return 0;
    size_t j = n - 1;
    while (a[j] <= a[i - 1]) j--;
    int t = a[i - 1]; a[i - 1] = a[j]; a[j] = t;
    for (size_t l = i, r = n - 1; l < r; l++, r--) { t = a[l]; a[l] = a[r]; a[r] = t; }
    return 1;
}

int p1_prev_permutation(int *a, size_t n) {
    if (n < 2) return 0;
    size_t i = n - 1;
    while (i > 0 && a[i - 1] <= a[i]) i--;
    if (i == 0) return 0;
    size_t j = n - 1;
    while (a[j] >= a[i - 1]) j--;
    int t = a[i - 1]; a[i - 1] = a[j]; a[j] = t;
    for (size_t l = i, r = n - 1; l < r; l++, r--) { t = a[l]; a[l] = a[r]; a[r] = t; }
    return 1;
}

int p1_is_sorted(const int *a, size_t n) {
    for (size_t i = 1; i < n; i++) if (a[i - 1] > a[i]) return 0;
    return 1;
}

size_t p1_stable_dedup(const int *a, size_t n, int *out) {
    size_t m = 0;
    for (size_t i = 0; i < n; i++) {
        size_t j = 0;
        for (; j < m; j++) if (out[j] == a[i]) break;
        if (j == m) out[m++] = a[i];
    }
    return m;
}

size_t p1_move_zeroes(int *a, size_t n) {
    size_t w = 0, z = 0;
    for (size_t i = 0; i < n; i++) {
        if (a[i] != 0) a[w++] = a[i];
        else z++;
    }
    for (size_t i = 0; i < z; i++) a[w + i] = 0;
    return z;
}

size_t p1_partition_parity(int *a, size_t n) {
    size_t lo = 0, hi = n;
    while (lo < hi) {
        while (lo < hi && (a[lo] & 1) == 0) lo++;
        while (lo < hi && (a[hi - 1] & 1) == 1) hi--;
        if (lo < hi) { int t = a[lo]; a[lo] = a[hi - 1]; a[hi - 1] = t; }
    }
    return lo;
}

/* 原地合并：逐个元素往前插，每插一个搬一整段 */
size_t p1_merge_inplace(int *a, size_t na, size_t nb) {
    size_t n = na + nb;
    for (size_t i = na; i < n; i++) {
        int v = a[i];
        size_t j = i;
        while (j > 0 && a[j - 1] > v) { a[j] = a[j - 1]; j--; }
        a[j] = v;
    }
    return n;
}

size_t p1_merge_k(const int *a, size_t na, const int *b, size_t nb,
                  const int *c, size_t nc, int *out) {
    int *t = (int *)malloc((na + nb) * sizeof(int));
    if (!t) return 0;
    size_t m = p1_union_sorted(a, na, b, nb, t);
    size_t r = p1_union_sorted(t, m, c, nc, out);
    free(t);
    return r;
}

void p1_sort_by_key(int *keys, int *vals, size_t n) {
    for (size_t i = 1; i < n; i++) {
        int k = keys[i], v = vals[i];
        size_t j = i;
        while (j > 0 && keys[j - 1] > k) { keys[j] = keys[j - 1]; vals[j] = vals[j - 1]; j--; }
        keys[j] = k; vals[j] = v;
    }
}

size_t p1_left_rotate(int *a, size_t n, size_t k) {
    if (n == 0) return 0;
    k %= n;
    for (size_t r = 0; r < k; r++) {
        int t = a[0];
        for (size_t i = 1; i < n; i++) a[i - 1] = a[i];
        a[n - 1] = t;
    }
    return k;
}

size_t p1_right_rotate(int *a, size_t n, size_t k) {
    if (n == 0) return 0;
    k %= n;
    for (size_t r = 0; r < k; r++) {
        int t = a[n - 1];
        for (size_t i = n - 1; i > 0; i--) a[i] = a[i - 1];
        a[0] = t;
    }
    return k;
}
