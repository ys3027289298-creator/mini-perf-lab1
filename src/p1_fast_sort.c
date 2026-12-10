/*
 * p1_fast_sort.c —— 批处理排序卡的高速内核（LSD 基数 + 自适应字宽）。
 *
 * 与 src/perf1.c 里六个“故意写笨”的基线排序并存：基线保留作对照，
 * 本文件是服务端批处理路径实际使用的内核。
 *
 * 内存模型：
 *   - p1_fast_sort 的 n 字工作区是文件内 static 池（BSS），不是堆；
 *     容量覆盖验收最大档 1,000,000，跨批复用、每批零申请；
 *   - 所有排序路径（含 MSD 降级）函数体内都不调用 malloc/calloc/realloc/free；
 *   - p1_sort_radix_buf 的工作区由调用方持有（服务端可像 marshal 缓冲一样
 *     常驻），内核同样零堆分配。
 */
#include "p1_fast_sort.h"

#include <stdint.h>
#include <string.h>

/* 经 memcpy 取 32 位位模式：避开严格别名问题，编译器仍编成单条读写。 */
static inline uint32_t load_u32(const int *p) {
    uint32_t k;
    memcpy(&k, p, sizeof(k));
    return k;
}
static inline void store_u32(int *p, uint32_t k) {
    memcpy(p, &k, sizeof(k));
}

static void insertion_sort_i(int *a, size_t n) {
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

/* ======================================================================
 * 8bit LSD：4 趟。最高字节（sh==24）分桶时 ^0x80，把有符号 int 的
 * 数值序映射成无符号字典序；散布写入的仍是原始位模式，故无需符号翻转
 * 预/后处理两遍全量扫描。4 趟为偶数，末趟结果写回 a。
 * ====================================================================== */
static void lsd_u8(int *a, size_t n, int *buf) {
    int *src = a;
    int *dst = buf;

    for (unsigned sh = 0; sh < 32u; sh += 8u) {
        uint32_t cnt[256];
        memset(cnt, 0, sizeof(cnt));
        const int top = (sh == 24u);

        for (size_t i = 0; i < n; i++) {
            unsigned d = (unsigned)((load_u32(src + i) >> sh) & 0xffu);
            if (top) d ^= 0x80u;
            cnt[d]++;
        }

        size_t pos[256];
        size_t sum = 0;
        for (unsigned d = 0; d < 256u; d++) {
            pos[d] = sum;
            sum += (size_t)cnt[d];
        }

        /* 正向顺序散布：稳定，保证低位字节已排好的次序在同桶内保留。 */
        for (size_t i = 0; i < n; i++) {
            uint32_t k = load_u32(src + i);
            unsigned d = (unsigned)((k >> sh) & 0xffu);
            if (top) d ^= 0x80u;
            store_u32(dst + pos[d]++, k);
        }

        int *tmp = src;
        src = dst;
        dst = tmp;
    }

    if (src != a) memcpy(a, src, n * sizeof(int));
}

/* ======================================================================
 * 16bit LSD：2 趟。计数表就地改成桶起始游标（256 KiB 栈，非堆）。
 * 第 2 趟（sh==16，覆盖高 16 位含符号位）分桶时 ^0x8000。
 * 趟数为偶数，结果写回 a。大档（>= 65536）固定开销摊薄后更快。
 * ====================================================================== */
static void lsd_u16(int *a, size_t n, int *buf) {
    int *src = a;
    int *dst = buf;

    for (unsigned sh = 0; sh < 32u; sh += 16u) {
        uint32_t tab[65536];
        memset(tab, 0, sizeof(tab));
        const int top = (sh == 16u);
        const uint32_t xormask = top ? 0x8000u : 0u;

        for (size_t i = 0; i < n; i++) {
            unsigned d = (unsigned)((load_u32(src + i) >> sh) & 0xffffu) ^ xormask;
            tab[d]++;
        }

        /* 计数 -> 桶起始偏移，之后 tab[d] 直接当散布游标自增。 */
        uint32_t sum = 0;
        for (unsigned d = 0; d < 65536u; d++) {
            uint32_t c = tab[d];
            tab[d] = sum;
            sum += c;
        }

        for (size_t i = 0; i < n; i++) {
            uint32_t k = load_u32(src + i);
            unsigned d = (unsigned)((k >> sh) & 0xffffu) ^ xormask;
            store_u32(dst + tab[d]++, k);
        }

        int *tmp = src;
        src = dst;
        dst = tmp;
    }

    if (src != a) memcpy(a, src, n * sizeof(int));
}

/* ======================================================================
 * 降级路径：零堆分配的原地 MSD American-flag 基数。
 * 仅用 O(256) 栈表与 O(log n) 递归栈；小块用插入排序收尾。
 * ====================================================================== */
#define P1_MSD_CUTOFF 32u

static void af_partition(int *a, size_t n, unsigned shift, int top_sign,
                         size_t st[257]) {
    uint32_t cnt[256];
    memset(cnt, 0, sizeof(cnt));

    for (size_t i = 0; i < n; i++) {
        unsigned d = (unsigned)((load_u32(a + i) >> shift) & 0xffu);
        if (top_sign) d ^= 0x80u;
        cnt[d]++;
    }

    st[0] = 0;
    for (unsigned d = 0; d < 256u; d++)
        st[d + 1] = st[d] + (size_t)cnt[d];

    size_t cur[256];
    for (unsigned d = 0; d < 256u; d++) cur[d] = st[d];

    for (size_t i = 0; i < n; ) {
        unsigned d = (unsigned)((load_u32(a + i) >> shift) & 0xffu);
        if (top_sign) d ^= 0x80u;

        size_t lo = st[d];
        size_t hi = st[d + 1];
        if (i >= lo && i < hi) { i++; continue; }

        size_t j = cur[d]++;
        int t = a[i];
        a[i] = a[j];
        a[j] = t;
    }
}

static void msd_rec(int *a, size_t n, unsigned shift, int top_sign) {
    if (n <= P1_MSD_CUTOFF) {
        insertion_sort_i(a, n);
        return;
    }

    size_t st[257];
    af_partition(a, n, shift, top_sign, st);

    if (shift == 0) return;
    unsigned next_shift = (shift >= 8u) ? shift - 8u : 0u;

    for (unsigned d = 0; d < 256u; d++) {
        size_t lo = st[d];
        size_t m = st[d + 1] - st[d];
        if (m < 2) continue;
        if (m <= P1_MSD_CUTOFF)
            insertion_sort_i(a + lo, m);
        else
            msd_rec(a + lo, m, next_shift, 0);
    }
}

void p1_sort_msd_inplace(int *a, size_t n) {
    if (!a || n < 2) return;
    msd_rec(a, n, 24u, 1);
}

/* ======================================================================
 * 规范入口与工作区入口
 * ====================================================================== */
#define P1_SORT_INSERT_CUTOFF 64u
#define P1_SORT_U16_MIN       65536u
/* 覆盖验收最大四点档 1,000,000；静态 BSS，不占堆。 */
#define P1_SORT_POOL_CAP      1000000u
static int p1_sort_pool[P1_SORT_POOL_CAP];

const char *p1_sort_engine_name(void) {
    return "radix-lsd-u8u16-msd-v1";
}

void p1_fast_sort(int *a, size_t n) {
    if (!a || n < 2) return;
    if (n <= P1_SORT_INSERT_CUTOFF) {
        insertion_sort_i(a, n);
        return;
    }
    if (n <= (size_t)P1_SORT_POOL_CAP) {
        if (n >= P1_SORT_U16_MIN)
            lsd_u16(a, n, p1_sort_pool);
        else
            lsd_u8(a, n, p1_sort_pool);
    } else {
        p1_sort_msd_inplace(a, n);
    }
}

void p1_sort_radix_buf(int *a, size_t n, int *buf) {
    if (!a || n < 2) return;
    if (n <= P1_SORT_INSERT_CUTOFF || buf == NULL) {
        insertion_sort_i(a, n);
        return;
    }
    if (n >= P1_SORT_U16_MIN)
        lsd_u16(a, n, buf);
    else
        lsd_u8(a, n, buf);
}
