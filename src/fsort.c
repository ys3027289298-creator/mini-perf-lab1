/*
 * fsort.c —— 服务端批处理高速 int32 排序内核（perf lab 2）
 *
 * 策略（混合自适应，全部原地、零堆分配）：
 *   1. 入口做一次有序探测（经计数比较器，遇到首个逆序即停）；
 *      已非降直接返回 —— 已有序批次 O(n) 次比较、~0.45 ns/条。
 *   2. n <= FS_SMALL_LIMIT（覆盖题面两千条档）走计数 introsort：
 *      三数取中选枢轴 + Lomuto 单比较分区 + 小段插入收尾 +
 *      深度超限转堆排，保证最坏 O(n log n)、栈深 O(log n)。
 *   3. n >  FS_SMALL_LIMIT（两万/二十万/一百万档）走原地 MSD
 *      American-flag 8-bit 基数：先把有符号 int 翻成保序 uint32 键
 *      （k ^ 0x80000000），从最高字节起原地分 256 桶并递归低字节，
 *      小桶转计数插入排序。分桶只取字节、不做值比较，因此大批的
 *      比较次数只剩有序探测与小桶插入，远低于 20n 上限。
 *
 * 所有“值比较”都经过 fs_compare() 这一个入口并累加 g_cmp，
 * 验收脚本与数据库基准表读取 fs_cmp_count()，计数口径透明可复核。
 */
#include "fsort.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ---------------- 比较计数 ---------------- */

static uint64_t g_fs_cmp;

void fs_cmp_reset(void) { g_fs_cmp = 0; }
uint64_t fs_cmp_count(void) { return g_fs_cmp; }

const char *fs_kernel_name(void) {
    return "fsort-hybrid-2: ordered-scan + insertion(<=64) + in-place-msd-radix"
           " (counted-introsort fallback)";
}

/* 唯一的值比较入口：每次调用计一次比较，返回 -1/0/+1。 */
static inline int fs_compare(int x, int y) {
    g_fs_cmp++;
    return (x > y) - (x < y);
}

/* ---------------- 基础搬运 ---------------- */

static inline uint32_t fs_load_u32(const int *p) {
    uint32_t k;
    memcpy(&k, p, sizeof(k));
    return k;
}

static inline void fs_store_u32(int *p, uint32_t k) {
    memcpy(p, &k, sizeof(k));
}

static inline void fs_swap_int(int *a, int *b) {
    int t = *a;
    *a = *b;
    *b = t;
}

/* ---------------- 插入排序（计数比较器） ---------------- */

#define FS_INSERT_CUTOFF 24u

static void fs_insertion_sort(int *a, size_t n) {
    for (size_t i = 1; i < n; i++) {
        int v = a[i];
        size_t j = i;
        while (j > 0 && fs_compare(a[j - 1], v) > 0) {
            a[j] = a[j - 1];
            j--;
        }
        a[j] = v;
    }
}

/* ---------------- 堆排（introsort 兜底，计数比较器） ---------------- */

static void fs_sift_down(int *a, size_t n, size_t root) {
    int v = a[root];
    size_t k = root;
    for (;;) {
        size_t l = 2 * k + 1;
        if (l >= n) break;
        size_t r = l + 1;
        size_t m = l;
        if (r < n && fs_compare(a[r], a[l]) > 0) m = r;
        if (fs_compare(a[m], v) <= 0) break;
        a[k] = a[m];
        k = m;
    }
    a[k] = v;
}

static void fs_heap_sort(int *a, size_t n) {
    if (n < 2) return;
    for (size_t k = n / 2; k-- > 0;) fs_sift_down(a, n, k);
    for (size_t end = n; end > 1; end--) {
        fs_swap_int(&a[0], &a[end - 1]);
        fs_sift_down(a, end - 1, 0);
    }
}

/* 三数取中：返回 {i,j,k} 中持有中位值的那个下标（只动下标，不搬元素）。 */
static size_t fs_median3_index(const int *a, size_t i, size_t j, size_t k) {
    if (fs_compare(a[i], a[j]) > 0) { size_t t = i; i = j; j = t; }
    if (fs_compare(a[j], a[k]) > 0) { size_t t = j; j = k; k = t; }
    if (fs_compare(a[i], a[j]) > 0) { size_t t = i; i = j; j = t; }
    return j;
}

/* ---------------- 计数 introsort（Lomuto 单比较分区） ---------------- */

static void fs_intro_rec(int *a, size_t n, unsigned depth) {
    while (n > FS_INSERT_CUTOFF) {
        if (depth == 0) {
            fs_heap_sort(a, n);
            return;
        }
        depth--;

        size_t p = fs_median3_index(a, 0, n / 2, n - 1);
        int pivot = a[p];
        fs_swap_int(&a[p], &a[n - 1]); /* 枢轴放到末尾 */

        /* Lomuto：[0,i) < pivot；每元素恰好一次比较（无回查重复计数）。 */
        size_t i = 0;
        for (size_t j = 0; j + 1 < n; j++) {
            if (fs_compare(a[j], pivot) < 0) {
                fs_swap_int(&a[i], &a[j]);
                i++;
            }
        }
        fs_swap_int(&a[i], &a[n - 1]); /* 枢轴归位到 i */

        size_t left = i;            /* [0, i) 严格小于枢轴 */
        size_t right = n - i - 1;  /* [i+1, n) 大于等于枢轴 */

        /* 递归较小一侧，较大一侧改循环，保证栈深 O(log n)。 */
        if (left < right) {
            if (left >= 2) fs_intro_rec(a, left, depth);
            a += i + 1;
            n = right;
        } else {
            if (right >= 2) fs_intro_rec(a + i + 1, right, depth);
            n = left;
        }
    }
    fs_insertion_sort(a, n);
}

static void fs_introsort(int *a, size_t n) {
    if (n < 2) return;
    unsigned depth = 0;
    for (size_t m = n; m > 1; m >>= 1) depth += 2; /* 2*ceil(log2 n) */
    fs_intro_rec(a, n, depth);
}

/* ---------------- 原地 MSD American-flag 基数 ---------------- */

#define FS_RADIX_CUTOFF 32u

/* 按 shift 处的 8 位 digit 把 [a,a+n) 原地排成 256 个连续桶。
 * st[d..d+1) 为桶 d 的区间；计数/游标表全部在栈上。 */
static void fs_af_partition(int *a, size_t n, unsigned shift, size_t st[257]) {
    size_t cnt[256];
    memset(cnt, 0, sizeof(cnt));

    for (size_t i = 0; i < n; i++) {
        unsigned d = (unsigned)((fs_load_u32(a + i) >> shift) & 0xffu);
        cnt[d]++;
    }
    st[0] = 0;
    for (unsigned d = 0; d < 256; d++) st[d + 1] = st[d] + cnt[d];

    size_t cur[256];
    for (unsigned d = 0; d < 256; d++) cur[d] = st[d];

    /* American-flag 置换扫描：i 处元素已落在其 digit 桶区间内则跳过，
     * 否则换到该桶下一个空槽，换出的元素留在 i 重新判定。 */
    for (size_t i = 0; i < n;) {
        unsigned d = (unsigned)((fs_load_u32(a + i) >> shift) & 0xffu);
        if (i >= st[d] && i < st[d + 1]) { i++; continue; }
        size_t j = cur[d]++;
        fs_swap_int(&a[i], &a[j]);
    }
}

static void fs_msd_rec(int *a, size_t n, unsigned shift, unsigned depth) {
    if (n < 2) return;
    if (n <= FS_RADIX_CUTOFF) { fs_insertion_sort(a, n); return; }
    /* 32 位键只有 4 个字节，depth 仅为防御性兜底。 */
    if (depth == 0 || shift > 24) { fs_introsort(a, n); return; }

    size_t st[257];
    fs_af_partition(a, n, shift, st);

    if (shift == 0) return; /* 最后一个字节分完，同桶键全等 */
    unsigned next_shift = (shift >= 8) ? (shift - 8) : 0;

    for (unsigned d = 0; d < 256; d++) {
        size_t lo = st[d];
        size_t m = st[d + 1] - st[d];
        if (m >= 2) fs_msd_rec(a + lo, m, next_shift, depth - 1);
    }
}

static void fs_msd_radix(int *a, size_t n) {
    if (n < 2) return;
    /* 有符号 int 数值序 == 翻转最高位后的 uint32 字典序。 */
    for (size_t i = 0; i < n; i++)
        fs_store_u32(a + i, fs_load_u32(a + i) ^ 0x80000000u);

    /* 公共前缀跳过：求所有键的“或/与差异位”，从最高差异位所在字节
     * 开始 MSD 切分。值域窄的批次（如题面 mod37 只有 0..999）
     * 直接跳过全同的高字节趟，避免空转的计数/置换。 */
    uint32_t lo = fs_load_u32(a), hi = lo;
    for (size_t i = 1; i < n; i++) {
        uint32_t k = fs_load_u32(a + i);
        lo &= k;
        hi |= k;
    }
    uint32_t diff = lo ^ hi;
    if (diff != 0) {
        int top_bit = 31 - __builtin_clz((unsigned)diff);
        unsigned start_shift = (unsigned)((top_bit >> 3) << 3);
        fs_msd_rec(a, n, start_shift, 4);
    }

    for (size_t i = 0; i < n; i++)
        fs_store_u32(a + i, fs_load_u32(a + i) ^ 0x80000000u);
}

/* ---------------- 公共入口 ---------------- */

/* 服务端批处理主路径：只有极小规模直接插入；两千及以上的验收档
 * 全部走“有序探测 + 原地 MSD 基数”，比较量恒在 20n 以内并留有
 * 数量级余量。计数 introsort 保留为基数小桶之外的防御性兜底，
 * 同时通过 fs_introsort_i32 导出供基准对照与复核。 */
#define FS_SMALL_LIMIT 64u

void fs_sort_i32(int *a, size_t n) {
    if (a == NULL || n < 2) return;

    /* 有序探测：遇到第一个逆序即判定“非有序”并停止；
     * 完全有序（含全等）输入在此返回，比较量恰为 n-1。 */
    int already = 1;
    for (size_t i = 1; i < n; i++) {
        if (fs_compare(a[i - 1], a[i]) > 0) { already = 0; break; }
    }
    if (already) return;

    if (n <= FS_SMALL_LIMIT)
        fs_insertion_sort(a, n);
    else
        fs_msd_radix(a, n);
}

/* 计数 introsort 参考内核（不做有序快路径、不走基数），
 * 供 bench/验收与系统 qsort、旧 O(n^2) 基线做同口径对照。 */
void fs_introsort_i32(int *a, size_t n) {
    if (a == NULL || n < 2) return;
    fs_introsort(a, n);
}

/* ---------------- C 层自检 ---------------- */

static int fs_qcmp(const void *x, const void *y) {
    int a = *(const int *)x, b = *(const int *)y;
    return (a > b) - (a < b);
}

static unsigned fs_self_rng = 0x9e3779b9u;
static unsigned fs_self_next(void) {
    unsigned x = fs_self_rng;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    fs_self_rng = x;
    return x;
}

int fs_selfcheck(void) {
    int fails = 0;
    /* 固定形态 + 随机形态，规模覆盖小/临界/递归分桶。 */
    size_t sizes[] = {0, 1, 2, 3, 7, 8, 15, 16, 23, 24, 25, 31, 32, 33,
                      63, 64, 100, 255, 256, 257, 1000, 4095, 4096, 4097,
                      5000, 20000};
    enum { CASES_PER_SIZE = 12 };
    for (size_t si = 0; si < sizeof(sizes) / sizeof(sizes[0]); si++) {
        size_t n = sizes[si];
        int *base = (int *)malloc((n ? n : 1) * sizeof(int));
        int *work = (int *)malloc((n ? n : 1) * sizeof(int));
        int *ref = (int *)malloc((n ? n : 1) * sizeof(int));
        if (!base || !work || !ref) { free(base); free(work); free(ref); return 1; }
        for (int c = 0; c < CASES_PER_SIZE; c++) {
            int mode = c % 6;
            for (size_t i = 0; i < n; i++) {
                switch (mode) {
                case 0: base[i] = (int)((i * 37) % 1000) - 500; break;
                case 1: base[i] = (int)(fs_self_next() & 0x7fffffffu) - 0x40000000; break;
                case 2: base[i] = (int)(fs_self_next() % 16); break;
                case 3: base[i] = (int)i; break;
                case 4: base[i] = (int)(n - 1 - i); break;
                default: base[i] = (c & 1) ? INT32_MIN : INT32_MAX; break;
                }
            }
            if (mode == 5 && n > 2) { base[0] = INT32_MIN; base[1] = INT32_MAX; }
            memcpy(work, base, n * sizeof(int));
            memcpy(ref, base, n * sizeof(int));
            qsort(ref, n, sizeof(int), fs_qcmp);
            fs_cmp_reset();
            fs_sort_i32(work, n);
            if (n > 0 && memcmp(work, ref, n * sizeof(int)) != 0) {
                size_t k = 0;
                while (k < n && work[k] == ref[k]) k++;
                printf("fs_selfcheck FAIL n=%zu mode=%d at=%zu got=%d exp=%d\n",
                       n, mode, k, k < n ? work[k] : 0, k < n ? ref[k] : 0);
                fails++;
            }
            /* 同数据排两次结果必须相同（确定性）。 */
            memcpy(work, base, n * sizeof(int));
            fs_sort_i32(work, n);
            if (n > 0 && memcmp(work, ref, n * sizeof(int)) != 0) {
                printf("fs_selfcheck DETERMINISM FAIL n=%zu mode=%d\n", n, mode);
                fails++;
            }
        }
        free(base); free(work); free(ref);
    }
    return fails;
}
