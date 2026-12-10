/*
 * Perf Lab 2：有序表 lower_bound 的高性能实现。
 *
 * 设计要点：
 *   - lb_lower_bound_i32：分支尽量编译为 cmov 的标量二分，无分配；
 *   - lb_index_t：服务端"索引路径"使用的两级块目录。
 *       基准表按 LB_BLOCK=64 个 int 分块，d1[k] = 第 k 块最大值；
 *       d1 每 LB_GROUP=128 块组成一组，d2[j] = 该组最大值。
 *     查询时先在 d2 上二分收敛到组（约 log2(n/2048) 步、目录仅 KB 级、
 *     常驻 L1/L2），再用 SIMD 在组目录里找块，最后在 64 元素（256B）
 *     基准块内用 AVX2 一次比较定位；无 AVX2 时全程标量，语义不变。
 *   - lb_index_batch_i32：64 键分块，先收敛目录并预取目标基准块，
 *     再做块内精确扫描，用显式预取 + 独立迭代暴露内存级并行。
 *
 * 所有路径都保证与逐元素比较（线性 lower_bound）结果一致。
 */
#include "lb_fast.h"

#include <stdlib.h>
#include <string.h>

#if defined(__AVX2__)
#include <immintrin.h>
#endif

#ifndef LB_BLOCK
#define LB_BLOCK 64u   /* 基准块大小（int 数）：64*4=256B = 4 条 cache line */
#endif
#ifndef LB_GROUP
#define LB_GROUP 128u  /* 每组含多少个一级块（d1 段 128*4=512B） */
#endif
#ifndef LB_CHUNK
#define LB_CHUNK 128u  /* 批量分块大小（栈上暂存；越大预取距离/MLP 越足） */
#endif
#ifndef LB_PF_LOC
#define LB_PF_LOC 3    /* 预取的 cache 层次提示：3 = 所有层（prefetcht0） */
#endif

struct lb_index {
    int   *table;   /* 对齐的基准表副本，长度 n */
    int   *d1;       /* 一级目录：每个基准块的最大值，长度 nb */
    int   *d2;       /* 二级目录：每个 d1 组的最大值，长度 ng */
    size_t n, nb, ng;
};

/* 区间 [lo,hi) 上的 lower_bound：第一个 a[i] >= key；不存在则返回 hi。 */
static inline size_t lb_bin_ge(const int *a, size_t lo, size_t hi, int key) {
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        int less = (a[mid] < key);
        /* 写成两路选择，gcc -O3 通常生成 cmov，避免随机 key 下的分支误预测 */
        lo = less ? (mid + 1) : lo;
        hi = less ? hi : mid;
    }
    return lo;
}

size_t lb_lower_bound_i32(const int *a, size_t n, int key) {
    if (n == 0) return 0;
    return lb_bin_ge(a, 0, n, key);
}

void lb_lower_bound_batch_i32(const int *a, size_t n,
                             const int *keys, size_t m, uint64_t *out) {
    if (!a || !keys || !out) return;
    for (size_t k = 0; k < m; k++)
        out[k] = (uint64_t)lb_bin_ge(a, 0, n, keys[k]);
}

#if defined(__AVX2__)
/*
 * 在非降序段 p[0..len) 中返回第一个 p[i] >= key 的偏移。
 * 一次 8 路比较：cmpgt(key, v) 的 movemask 第 i 位为 1 表示 p[i] < key。
 * 有序时这些位是前缀；遇到非 0xFF 的块，最低的 0 位即首个 >= key。
 * 有符号比较直接成立，key=INT_MIN 也安全。
 */
static inline size_t lb_simd_first_ge(const int *p, size_t len, int key) {
    const __m256i kv = _mm256_set1_epi32(key);
    size_t i = 0;
    for (; i + 8 <= len; i += 8) {
        __m256i v = _mm256_loadu_si256((const __m256i *)(const void *)(p + i));
        __m256i lt = _mm256_cmpgt_epi32(kv, v); /* key > p[i]  <=>  p[i] < key */
        unsigned mask =
            (unsigned)_mm256_movemask_ps(_mm256_castsi256_ps(lt));
        if (mask != 0xFFu) {
            unsigned ge = (~mask) & 0xFFu;
            return i + (size_t)__builtin_ctz(ge);
        }
    }
    for (; i < len; i++)
        if (p[i] >= key) return i;
    return len;
}
#else
static inline size_t lb_simd_first_ge(const int *p, size_t len, int key) {
    return lb_bin_ge(p, 0, len, key);
}
#endif

/* 块内精确下界（返回相对块首的偏移）。 */
static inline size_t lb_leaf_ge(const int *block, size_t len, int key) {
    return lb_simd_first_ge(block, len, key);
}

lb_index_t *lb_index_build_i32(const int *a, size_t n) {
    if (!a && n != 0) return NULL;
    lb_index_t *ix = (lb_index_t *)calloc(1, sizeof(*ix));
    if (!ix) return NULL;
    ix->n = n;
    ix->nb = (n + LB_BLOCK - 1) / LB_BLOCK;
    ix->ng = (ix->nb + LB_GROUP - 1) / LB_GROUP;

    size_t table_bytes = (n * sizeof(int) + 63u) & ~(size_t)63u;
    if (table_bytes == 0) table_bytes = 64;
    ix->table = (int *)aligned_alloc(64, table_bytes);
    ix->d1 = (int *)malloc((ix->nb ? ix->nb : 1) * sizeof(int));
    ix->d2 = (int *)malloc((ix->ng ? ix->ng : 1) * sizeof(int));
    if (!ix->table || !ix->d1 || !ix->d2) {
        free(ix->table); free(ix->d1); free(ix->d2); free(ix);
        return NULL;
    }
    if (n) memcpy(ix->table, a, n * sizeof(int));

    for (size_t i = 0; i < ix->nb; i++) {
        size_t e = (i + 1) * LB_BLOCK;
        if (e > n) e = n;
        ix->d1[i] = ix->table[e - 1]; /* 块最大值（表非降序 => 块尾） */
    }
    for (size_t j = 0; j < ix->ng; j++) {
        size_t e = (j + 1) * LB_GROUP;
        if (e > ix->nb) e = ix->nb;
        ix->d2[j] = ix->d1[e - 1];    /* 组最大值 */
    }
    return ix;
}

void lb_index_free(lb_index_t *ix) {
    if (!ix) return;
    free(ix->table);
    free(ix->d1);
    free(ix->d2);
    free(ix);
}

/*
 * 把 key 收敛到唯一可能包含答案的基准块。
 * 输出 [*st, *st + *len)：
 *   - 正常：目标块区间（len > 0）；
 *   - key 大于全表：*st = n, *len = 0（调用方直接得到位置 n）；
 *   - 小表（n <= 64）：整表作为一个"块"，走块内 SIMD/标量扫描。
 */
static inline void lb_narrow_leaf(const lb_index_t *ix, int key,
                                  size_t *st, size_t *len) {
    const size_t n = ix->n;
    if (n <= LB_BLOCK * 2u) {
        *st = 0;
        *len = n;
        return;
    }

    size_t g = lb_bin_ge(ix->d2, 0, ix->ng, key);
    if (g == ix->ng) {                 /* 所有组最大值都 < key => 全表 < key */
        *st = n;
        *len = 0;
        return;
    }

    size_t g0 = g * LB_GROUP;
    size_t g1 = g0 + LB_GROUP;
    if (g1 > ix->nb) g1 = ix->nb;

    size_t b = g0 + lb_simd_first_ge(ix->d1 + g0, g1 - g0, key);

    size_t s = b * LB_BLOCK;
    size_t e = s + LB_BLOCK;
    if (e > n) e = n;
    *st = s;
    *len = e - s;
}

size_t lb_index_lower_bound(const lb_index_t *ix, int key) {
    if (!ix) return 0;
    size_t st, len;
    lb_narrow_leaf(ix, key, &st, &len);
    if (len == 0) return st;           /* st == n：key 大于所有元素 */
    return st + lb_leaf_ge(ix->table + st, len, key);
}

void lb_index_batch_i32(const lb_index_t *ix,
                        const int *keys, size_t m, uint64_t *out) {
    if (!ix || !keys || !out) return;

    size_t k = 0;
    for (; k + LB_CHUNK <= m; k += LB_CHUNK) {
        size_t st[LB_CHUNK];
        size_t len[LB_CHUNK];

        /* 阶段 1：目录收敛（热数据、独立迭代），并把目标基准块的所有
         * cache line 提前预取（块内扫描时这些行已在 L1/L2）。 */
        for (size_t j = 0; j < LB_CHUNK; j++) {
            int key = keys[k + j];
            lb_narrow_leaf(ix, key, &st[j], &len[j]);
            if (len[j]) {
                const char *base = (const char *)(ix->table + st[j]);
                size_t bytes = len[j] * sizeof(int);
                for (size_t off = 0; off < bytes; off += 64)
                    __builtin_prefetch(base + off, 0, LB_PF_LOC);
            }
        }
        /* 阶段 2：块内精确扫描（彼此独立，CPU 可跨查询重叠缓存/内存延迟）。 */
        for (size_t j = 0; j < LB_CHUNK; j++) {
            int key = keys[k + j];
            if (len[j] == 0) {
                out[k + j] = (uint64_t)st[j];   /* st == n */
            } else {
                out[k + j] = (uint64_t)(st[j] +
                    lb_leaf_ge(ix->table + st[j], len[j], key));
            }
        }
    }
    for (; k < m; k++)
        out[k] = (uint64_t)lb_index_lower_bound(ix, keys[k]);
}

size_t lb_index_n(const lb_index_t *ix) { return ix ? ix->n : 0; }

size_t lb_index_dir_bytes(const lb_index_t *ix) {
    if (!ix) return 0;
    return (ix->nb + ix->ng) * sizeof(int);
}

size_t lb_index_table_bytes(const lb_index_t *ix) {
    if (!ix) return 0;
    return ix->n * sizeof(int);
}
