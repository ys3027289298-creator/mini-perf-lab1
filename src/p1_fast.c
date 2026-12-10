#include "p1_fast.h"
#include <stdint.h>
#include <string.h>

/* =====================================================================
 * 快速排序路径：American-Flag 原地 MSD 基数排序 + 插入排序收尾
 *
 * 为什么选它：
 *   - 相对气泡/插入/O(n^2) 慢实现，复杂度降到 O(4n + 小区间插入)，
 *     n=8000 与 n=600000 在本机（含并发负载）都有数量级余量；
 *   - 全程只在栈上放 256 项计数与偏移表，不做任何堆分配，
 *     满足“排序路径堆峰值 <= 2 MiB”（实测增量为 0）；
 *   - 最高字节按“翻转符号位”后的键分桶，负数排在正数之前，
 *     桶内继续按低 3 字节从高到低分区，最终次序就是有符号升序。
 * ===================================================================== */

#define P1_AF_CUTOFF 32u

/* 小区间直接插入排序：随机小桶上比继续基数分区更快，且对近有序数据友好 */
static void p1_af_insertion(int *a, size_t lo, size_t hi) {
    for (size_t i = lo + 1; i <= hi; i++) {
        int v = a[i];
        size_t j = i;
        while (j > lo && a[j - 1] > v) {
            a[j] = a[j - 1];
            j--;
        }
        a[j] = v;
    }
}

/* 取第 shift 位开始的 8 位数字；shift==24（最高字节）时翻转符号位，
 * 使“有符号 int 的大小序”映射为“无符号字节的字典序”。 */
static inline unsigned p1_af_digit(int v, int shift) {
    uint32_t k;
    memcpy(&k, &v, sizeof(k));
    if (shift == 24) k ^= 0x80000000u;
    return (unsigned)((k >> shift) & 0xFFu);
}

static void p1_af_rec(int *a, size_t lo, size_t hi, int shift) {
    size_t n = hi - lo + 1;
    if (n < P1_AF_CUTOFF) {
        p1_af_insertion(a, lo, hi);
        return;
    }
    if (shift < 0) return;

    /* 1) 统计 256 个桶的元素个数 */
    size_t cnt[256];
    memset(cnt, 0, sizeof(cnt));
    for (size_t i = lo; i <= hi; i++)
        cnt[p1_af_digit(a[i], shift)]++;

    /* 2) 前缀和得到每个桶在本段内的绝对起止边界：
     *    桶 d 占据 [start[d], start[d+1])，start[256] == hi+1 */
    size_t start[257];
    start[0] = lo;
    for (int d = 0; d < 256; d++)
        start[d + 1] = start[d] + cnt[d];

    /* 3) 原地把元素交换进各自桶区（in-place counting partition）。
     *    cur[d] 是桶 d 的下一个待填槽位；扫描位置 i 上的元素若已落在
     *    自己数字对应的桶区间内则前进，否则与该桶当前槽位交换后重看。
     *    计数守恒保证 cur[d] 不会越过 start[d+1]。 */
    size_t cur[256];
    memcpy(cur, start, sizeof(size_t) * 256);

    for (size_t i = lo; i < hi + 1; ) {
        unsigned d = p1_af_digit(a[i], shift);
        if (i >= start[d] && i < start[d + 1]) {
            i++;
            continue;
        }
        size_t j = cur[d]++;
        int t = a[i];
        a[i] = a[j];
        a[j] = t;
    }

    /* 4) 递归处理各非空桶；桶已很小或到最低字节时用插入排序收尾 */
    for (int d = 0; d < 256; d++) {
        size_t bl = start[d];
        size_t bh = start[d + 1]; /* 半开 */
        if (bh <= bl) continue;
        size_t bn = bh - bl;
        if (bn < P1_AF_CUTOFF || shift == 0)
            p1_af_insertion(a, bl, bh - 1);
        else
            p1_af_rec(a, bl, bh - 1, shift - 8);
    }
}

void p1_af_radix_sort(int *a, size_t n) {
    if (a == NULL || n < 2) return;
    p1_af_rec(a, 0, n - 1, 24);
}

/* 验收与绑定使用的推荐入口 */
void p1_fast_sort(int *a, size_t n) {
    p1_af_radix_sort(a, n);
}

int p1_fast_is_sorted(const int *a, size_t n) {
    if (a == NULL) return 0;
    for (size_t i = 1; i < n; i++)
        if (a[i - 1] > a[i]) return 0;
    return 1;
}

/* =====================================================================
 * LSD 256 桶基数排序：4 趟稳定散布，scratch 外部提供、可跨批复用。
 * 符号位翻转后按无符号 32 位逐字节排序，结束后翻回原值。
 * ===================================================================== */
void p1_radix_sort_fast(int *a, size_t n, int *scratch) {
    if (a == NULL || n < 2) return;
    if (scratch == NULL) {
        /* 没有外部缓冲也不能让调用方拿到未排序结果：退化为零分配路径 */
        p1_fast_sort(a, n);
        return;
    }

    for (size_t i = 0; i < n; i++) {
        uint32_t k;
        memcpy(&k, &a[i], sizeof(k));
        k ^= 0x80000000u;
        memcpy(&a[i], &k, sizeof(k));
    }

    for (int shift = 0; shift < 32; shift += 8) {
        size_t hist[256];
        memset(hist, 0, sizeof(hist));
        int any = 0;
        for (size_t i = 0; i < n; i++) {
            uint32_t k;
            memcpy(&k, &a[i], sizeof(k));
            unsigned d = (unsigned)((k >> shift) & 0xFFu);
            hist[d]++;
            if (d) any = 1;
        }
        /* 本趟所有 key 的该字节都是 0：恒等排列，跳过 */
        if (!any) continue;

        size_t sum = 0;
        for (int d = 0; d < 256; d++) {
            size_t c = hist[d];
            hist[d] = sum;
            sum += c;
        }
        for (size_t i = 0; i < n; i++) {
            uint32_t k;
            memcpy(&k, &a[i], sizeof(k));
            unsigned d = (unsigned)((k >> shift) & 0xFFu);
            scratch[hist[d]++] = (int)k;
        }
        memcpy(a, scratch, n * sizeof(int));
    }

    for (size_t i = 0; i < n; i++) {
        uint32_t k;
        memcpy(&k, &a[i], sizeof(k));
        k ^= 0x80000000u;
        memcpy(&a[i], &k, sizeof(k));
    }
}
