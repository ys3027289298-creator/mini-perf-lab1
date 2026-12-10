/*
 * p1_rs.c —— 区间和前缀引擎实现。
 *
 * 热路径只有 O(1) 的两次前缀读；建表是单趟顺序扫描，O(n) 且只有一次
 * 堆分配（句柄结构与前缀数组同块）。不依赖任何第三方库。
 */
#include "p1_rs.h"

#include <stdlib.h>

struct p1_rs_table {
    size_t   n;      /* 输入元素个数 */
    int64_t *pref;   /* 指向同一块分配内、句柄之后的 n+1 个 int64 */
};

p1_rs_table *p1_rs_build(const int *a, size_t n) {
    /* 单块分配：头部 + (n+1) 个前缀值；pref 紧跟句柄，天然 8 字节对齐。 */
    size_t bytes = sizeof(p1_rs_table) + (n + 1) * sizeof(int64_t);
    p1_rs_table *t = (p1_rs_table *)malloc(bytes);
    if (t == NULL) return NULL;

    t->n = n;
    t->pref = (int64_t *)(void *)(t + 1);

    int64_t acc = 0;
    t->pref[0] = 0;
    for (size_t i = 0; i < n; i++) {
        /* int 先提升到 int64 再累加，与旧 p1_range_sum 的 long 累加同序列。 */
        acc += (int64_t)a[i];
        t->pref[i + 1] = acc;
    }
    return t;
}

void p1_rs_free(p1_rs_table *t) {
    /* 句柄与前缀同块，一次 free 即可；NULL 安全。 */
    free(t);
}

size_t p1_rs_n(const p1_rs_table *t) {
    return t == NULL ? 0 : t->n;
}

size_t p1_rs_bytes(const p1_rs_table *t) {
    if (t == NULL) return 0;
    return sizeof(p1_rs_table) + (t->n + 1) * sizeof(int64_t);
}

int64_t p1_rs_query(const p1_rs_table *t, size_t lo, size_t hi) {
    if (t == NULL) return 0;
    size_t n = t->n;
    /* 半开区间合法性：空区间 lo==hi 放行（差值自然为 0）；
     * lo>hi 或右端越界按旧基线口径返回 0。 */
    if (lo > hi || hi > n) return 0;
    return p1_rs_pref_sum(t->pref, lo, hi);
}

size_t p1_rs_batch(const p1_rs_table *t,
                   const size_t *lo, const size_t *hi,
                   size_t k, int64_t *out) {
    if (t == NULL || out == NULL) return 0;
    if (k == 0) return 0;
    if (lo == NULL || hi == NULL) return 0;

    const int64_t *pref = t->pref;
    const size_t n = t->n;
    for (size_t i = 0; i < k; i++) {
        size_t l = lo[i];
        size_t h = hi[i];
        if (l > h || h > n) {
            out[i] = 0;
        } else {
            out[i] = pref[h] - pref[l];
        }
    }
    return k;
}

int64_t p1_rs_ref_sum(const int *a, size_t lo, size_t hi) {
    if (a == NULL || lo > hi) return 0;
    int64_t s = 0;
    for (size_t i = lo; i < hi; i++) s += (int64_t)a[i];
    return s;
}
