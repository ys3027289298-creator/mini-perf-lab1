#include "sort_fast.h"

#include <stdlib.h>
#include <string.h>
#include <stdint.h>

/*
 * sort_fast —— 两千七百万 / 五千四百万 int 的整批升序内核
 *
 * 题面基线是一轮一轮把数挪到位置上的慢路径：值范围越宽、
 * 越互不相同，基数趟数越多、越慢；大量重复（值范围窄）时趟数少；
 * 全等时范围跨度为零，旧实现直接空转返回。验收要求两档规模
 * 单次调用都在 8 秒以内，且五条正确性要求一条不能破。
 *
 * 本文件给出生产路径：
 *   1. 键变换 key = (uint32_t)v ^ 0x80000000：int32 的数值序
 *      恰好等于变换后 uint32 的字典序，负数/正数/INT_MIN/INT_MAX
 *      全部落在同一条无符号序上，无需特殊分支。
 *   2. 顶层先单遍检查已有序（含全部相等）：有序输入直接返回，
 *      全等 54M 也只付一遍顺序读的代价，不进基数置换。
 *   3. 否则做 8 位 MSD 基数（American Flag 原地换位）：
 *      计数 -> 前缀边界 -> 按桶原地交换，递归处理高位桶；
 *      某一字节在桶内全同就跳过该趟；小桶（<= SF_CUTOFF）
 *      用插入排序收尾。32 位键最多 4 个字节层，递归深度 <= 4。
 *   4. 全程零堆分配，三张 256 项表在栈上；不使用任何
 *      -march 特化指令，-O2 通用 x86-64 即可拿到主要带宽。
 *
 * 正确性由 tests/test_sort_fast.c 的海量对拍（含 ASan）与
 * bench/sort_fast_bench.c 的 27M/54M qsort 参考逐字节比对兜底。
 */

#define SF_CUTOFF 48

int p1_fast_cutoff(void) { return SF_CUTOFF; }

static void sf_insertion(int *a, size_t n) {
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

static inline uint32_t sf_key(int v) {
    return (uint32_t)(uint32_t)v ^ 0x80000000u;
}

static inline unsigned sf_digit(int v, int shift) {
    return (unsigned)((sf_key(v) >> shift) & 0xFFu);
}

/*
 * 对 a[0..n) 按 key 的第 shift..0 位做 MSD 排序。
 * 进入时高层字节已由祖先桶固定；shift 只取 24/16/8/0（或 -1 收尾）。
 */
static void sf_msd(int *a, size_t n, int shift) {
    if (n < 2) return;
    if (n <= (size_t)SF_CUTOFF) {
        sf_insertion(a, n);
        return;
    }
    if (shift < 0) return; /* 32 位已分完：桶内键完全相同 */

    size_t cnt[256];
    memset(cnt, 0, sizeof(cnt));
    for (size_t i = 0; i < n; i++) cnt[sf_digit(a[i], shift)]++;

    int dmin = -1, dmax = -1;
    for (int d = 0; d < 256; d++) {
        if (cnt[d] != 0) {
            if (dmin < 0) dmin = d;
            dmax = d;
        }
    }

    /* 当前字节在整个桶里都一样：这一趟没有切分作用，直接下探低字节。 */
    if (dmin == dmax) {
        sf_msd(a, n, shift - 8);
        return;
    }

    size_t start[256], pos[256], end[256];
    size_t acc = 0;
    for (int d = 0; d < 256; d++) {
        start[d] = acc;
        pos[d] = acc;
        acc += cnt[d];
        end[d] = acc;
    }

    /* American Flag：把每个元素原地换进它所属的字节桶。
     * 外层按桶顺序推进；pos[d] 始终是桶 d 下一个待填槽。 */
    for (int b = dmin; b <= dmax; b++) {
        while (pos[b] < end[b]) {
            unsigned db = sf_digit(a[pos[b]], shift);
            if ((int)db == b) {
                pos[b]++;
                continue;
            }
            size_t dst = pos[db];
            int t = a[pos[b]];
            a[pos[b]] = a[dst];
            a[dst] = t;
            pos[db]++;
        }
    }

    if (shift == 0) return; /* 最低字节已分完，桶内键相同 */

    for (int d = dmin; d <= dmax; d++) {
        size_t c = cnt[d];
        if (c < 2) continue;
        int *bucket = a + start[d];
        if (c <= (size_t)SF_CUTOFF) {
            sf_insertion(bucket, c);
        } else {
            sf_msd(bucket, c, shift - 8);
        }
    }
}

void p1_fast_sort(int *a, size_t n) {
    if (n < 2 || a == NULL) return;

    /* 已有序（升序）是合法输出，直接返回；全等输入在此被同一遍扫描覆盖。
     * 遇到第一个逆序就提前结束扫描，随机数据通常只看前几个元素。 */
    for (size_t i = 1; i < n; i++) {
        if (a[i - 1] > a[i]) goto need_sort;
    }
    return;

need_sort:
    sf_msd(a, n, 24);
}

/* ---- 对拍参考：直接用 libc qsort，保证与生产路径独立 ---- */

static int sf_cmp_int(const void *x, const void *y) {
    int a = *(const int *)x;
    int b = *(const int *)y;
    return (a > b) - (a < b);
}

void p1_fast_sort_ref(int *a, size_t n) {
    if (n < 2 || a == NULL) return;
    qsort(a, n, sizeof(int), sf_cmp_int);
}
