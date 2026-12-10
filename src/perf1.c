#include "perf1.h"
#include <stdlib.h>
#include <string.h>
#include <limits.h>
#include <stdint.h>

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

/* ---- 去重 ----
 * 旧实现每来一个元素就线性重扫一遍已产出结果，是 O(n^2)：n 翻倍耗时变
 * 四倍（全唯一输入时 2000 条就要扫两百万次）。这里换成开放寻址哈希表
 * （线性探测），期望 O(n)，严格保持首次出现顺序。
 *
 * 堆约束：辅助堆 <= 输入的 30%（输入 n 个 int 共 4n 字节，预算 1.2n
 * 字节）。存值的哈希表每个槽要一个 int，若整张表额外 malloc，仅 n 槽
 * 就吃掉 100% 预算。因此把表拆成两段：
 *   主表 n 槽直接建在调用方给的 out[n] 上——输出缓冲不计辅助占用；
 *   溢出段 spill 额外申请 n/4 个 int（n 字节 = 输入的 25%）；
 *   另开 n 位“首次出现”位图（n/8 字节 = 3.1%）。
 * 合计辅助堆 28.1%，虚拟总槽 1.25n，负载因子 0.8。
 *
 * 两遍扫描，状态互不重叠，杜绝原地压缩的别名/驱逐问题：
 *   阶段1：out+spill 当值哈希表，位图标记每个下标是否首次出现；
 *   阶段2：哈希表不再使用，只按位图把首次出现值顺序写回 out 前部。
 * 全唯一时插入 n 个 distinct 进 1.25n 槽，永不填满；探测带步数上限，
 * 任何输入分布都不会死循环或丢数据。
 */

#define P1_EMPTY_SLOT INT_MIN   /* 空槽标记，真正的 INT_MIN 用标量单独处理 */
#define P1_SPILL_DIV  4u        /* spill 槽数 = n/4，辅助堆占输入 25% */

static uint32_t p1_hash32(uint32_t x) {
    /* 低乘哈希（lowbias32 风格）：比三轮 splitmix 便宜，任意 int 分布
     * （含顺序键、低基数）都能充分打散，不会塌成同一条探测链。 */
    x ^= x >> 16;
    x *= 0x7feb352dU;
    x ^= x >> 15;
    x *= 0x846ca68bU;
    x ^= x >> 16;
    return x;
}

/* 通用保序去重：辅助堆 = n/4 个 int + n 位（约输入的 28%），期望 O(n) */
static size_t p1_dedup_impl(const int *a, size_t n, int *out) {
    if (n == 0) return 0;
    if (n == 1) { out[0] = a[0]; return 1; }   /* 单元素必然只留一个 */

    size_t k = n / P1_SPILL_DIV;               /* 溢出段槽数，n>=2 时 k>=0 */
    if (k == 0) k = 1;                         /* 保证 total>1，取模永不除零 */
    size_t total = n + k;                      /* 虚拟总槽，负载 n/total<=0.8 */
    size_t nbytes = (n >> 3) + 1;              /* 首次出现位图，n 位 */

    /* 单次分配：spill 的 k 个 int 后接位图（按 8 字节对齐），只 malloc 一次 */
    size_t sp_bytes = k * sizeof(int);
    size_t fb_off = (sp_bytes + 7) & ~(size_t)7;
    unsigned char *block = (unsigned char *)malloc(fb_off + nbytes + 1);
    if (!block) return 0;
    int *spill = (int *)block;
    unsigned char *first = block + fb_off;

    for (size_t i = 0; i < n; i++) out[i] = P1_EMPTY_SLOT;
    for (size_t i = 0; i < k; i++) spill[i] = P1_EMPTY_SLOT;
    memset(first, 0, nbytes);

    int min_seen = 0;                          /* INT_MIN 不走哈希表 */
    for (size_t i = 0; i < n; i++) {
        int key = a[i];
        if (key == P1_EMPTY_SLOT) {
            if (!min_seen) {
                min_seen = 1;
                first[i >> 3] |= (unsigned char)(1u << (i & 7));
            }
            continue;
        }
        /* 逻辑地址 [0,total)：<n 落在主表 out，否则落在 spill */
        size_t pos = (size_t)p1_hash32((uint32_t)key) % total;
        size_t guard = 0;                      /* 负载 0.8，正常几步即止 */
        int cur = pos < n ? out[pos] : spill[pos - n];
        while (cur != P1_EMPTY_SLOT && cur != key && guard < total) {
            if (++pos == total) pos = 0;
            guard++;
            cur = pos < n ? out[pos] : spill[pos - n];
        }
        if (cur == P1_EMPTY_SLOT) {            /* 首次出现 */
            if (pos < n) out[pos] = key; else spill[pos - n] = key;
            first[i >> 3] |= (unsigned char)(1u << (i & 7));
        }
    }

    /* 阶段2：哈希表使命结束，按位图把首次出现值顺序压缩到 out 前部 */
    size_t m = 0;
    for (size_t i = 0; i < n; i++)
        if ((first[i >> 3] >> (i & 7)) & 1u)
            out[m++] = a[i];

    free(block);
    return m;
}

/* 已排序输入：相邻比较即可，线性时间且零辅助堆 */
size_t p1_dedup_sorted(const int *a, size_t n, int *out) {
    if (n == 0) return 0;
    size_t m = 0;
    out[m++] = a[0];
    for (size_t i = 1; i < n; i++)
        if (a[i] != out[m - 1]) out[m++] = a[i];
    return m;
}

/* 任意输入的保序去重，期望 O(n)，辅助堆约为输入的 28% */
size_t p1_dedup_hash(const int *a, size_t n, int *out) {
    return p1_dedup_impl(a, n, out);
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
    size_t lo = 0, i = 0, hi = n;
    while (i < hi) {
        if (a[i] < pivot) { int t = a[lo]; a[lo] = a[i]; a[i] = t; lo++; i++; }
        else if (a[i] > pivot) { hi--; int t = a[i]; a[i] = a[hi]; a[hi] = t; }
        else i++;
    }
}

size_t p1_three_way(int *a, size_t n, int pivot, size_t *nless, size_t *nequal) {
    int *c = (int *)malloc(n * sizeof(int));
    if (!c) return 0;
    memcpy(c, a, n * sizeof(int));
    p1_dutch_flag(c, n, pivot);
    size_t l = 0, e = 0;
    for (size_t i = 0; i < n; i++) { if (c[i] < pivot) l++; else if (c[i] == pivot) e++; }
    for (size_t i = 0; i < n; i++) a[i] = c[i];
    if (nless) *nless = l;
    if (nequal) *nequal = e;
    free(c);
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
    return p1_dedup_impl(a, n, out);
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
