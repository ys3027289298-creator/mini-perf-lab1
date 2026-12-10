#include "p1_merge_fast.h"
#include <string.h>

/* ---------------- 不分叉的两段归并 ---------------- */

/* 用比较结果直接推进下标（相等取 a 侧），避免随机数据上的分支预测失败。
 * 每次迭代成对取数、只输出较小者；两路下标用掩码累加，不留分支。 */
static void merge_branchless(const int *a, size_t na, const int *b, size_t nb,
                             int *out) {
    size_t i = 0, j = 0, k = 0;
    while (i < na && j < nb) {
        int x = a[i], y = b[j];
        size_t t = (size_t)(x <= y);
        out[k++] = t ? x : y;
        i += t;
        j += t ^ 1;
    }
    if (i < na) memcpy(out + k, a + i, (na - i) * sizeof(int));
    if (j < nb) memcpy(out + k, b + j, (nb - j) * sizeof(int));
}

/* ---------------- 按名次切块，四路并发推进 ---------------- */

/* a、b 已升序，返回合并序列（稳定：相等取 a 侧）在名次 m 处的切分：
 * a 侧取走的个数 i，b 侧即为 m-i。切分点是满足下式的最大 i：
 *   i == 0 || j == nb || a[i-1] <= b[j]
 * 该式随 i 先真后假，二分找边界即可。该切分点的左右两段分别归并再拼接，
 * 与整段单路归并逐元素一致。 */
size_t p1_merge_split_rank(const int *a, size_t na, const int *b, size_t nb,
                           size_t m) {
    size_t lo = (m > nb) ? m - nb : 0;
    size_t hi = (m < na) ? m : na;
    while (lo < hi) {
        size_t i = lo + ((hi - lo + 1) >> 1);
        size_t j = m - i;
        int a_enough = (i == 0) || (j == nb) || (a[i - 1] <= b[j]);
        if (a_enough) lo = i; else hi = i - 1;
    }
    return lo;
}

/* 把输出按名次切成若干段，每段各自从头归并。各段之间没有数据依赖，
 * 多条归并主循环在同一轮里同时推进，比较延迟与访存可以重叠。
 * 段数取 4：与下面的四路展开一一对应，再多的段会摊薄每段的长度。 */
#define MERGE_CHUNKS 4
/* 每段至少这么多元素才值得切块；更小的输入直接单路归并。 */
#define MERGE_CHUNK_MIN 128

static void merge_chunked(const int *a, size_t na,
                          const int *b, size_t nb,
                          int *out) {
    size_t n = na + nb;
    size_t m[MERGE_CHUNKS + 1], ai[MERGE_CHUNKS + 1], bj[MERGE_CHUNKS + 1];
    m[0] = 0;
    ai[0] = 0;
    bj[0] = 0;
    for (int c = 1; c <= MERGE_CHUNKS; c++) {
        m[c] = (n * (size_t)c) / MERGE_CHUNKS;
        ai[c] = p1_merge_split_rank(a, na, b, nb, m[c]);
        bj[c] = m[c] - ai[c];
    }

    size_t i0 = ai[0], j0 = bj[0], i1 = ai[1], j1 = bj[1];
    size_t i2 = ai[2], j2 = bj[2], i3 = ai[3], j3 = bj[3];
    size_t e0 = ai[1], f0 = bj[1], e1 = ai[2], f1 = bj[2];
    size_t e2 = ai[3], f2 = bj[3], e3 = ai[4], f3 = bj[4];
    size_t k0 = m[0], k1 = m[1], k2 = m[2], k3 = m[3];

    while (i0 < e0 && j0 < f0 && i1 < e1 && j1 < f1 &&
           i2 < e2 && j2 < f2 && i3 < e3 && j3 < f3) {
        int x0 = a[i0], y0 = b[j0]; size_t t0 = (size_t)(x0 <= y0);
        int x1 = a[i1], y1 = b[j1]; size_t t1 = (size_t)(x1 <= y1);
        int x2 = a[i2], y2 = b[j2]; size_t t2 = (size_t)(x2 <= y2);
        int x3 = a[i3], y3 = b[j3]; size_t t3 = (size_t)(x3 <= y3);
        out[k0] = t0 ? x0 : y0;  k0++; i0 += t0; j0 += t0 ^ 1;
        out[k1] = t1 ? x1 : y1;  k1++; i1 += t1; j1 += t1 ^ 1;
        out[k2] = t2 ? x2 : y2;  k2++; i2 += t2; j2 += t2 ^ 1;
        out[k3] = t3 ? x3 : y3;  k3++; i3 += t3; j3 += t3 ^ 1;
    }
    /* 某段先触到本段边界时，该段剩余名次全归另一侧，整块搬完即可。 */
    if (i0 < e0 || j0 < f0)
        merge_branchless(a + i0, e0 - i0, b + j0, f0 - j0, out + k0);
    if (i1 < e1 || j1 < f1)
        merge_branchless(a + i1, e1 - i1, b + j1, f1 - j1, out + k1);
    if (i2 < e2 || j2 < f2)
        merge_branchless(a + i2, e2 - i2, b + j2, f2 - j2, out + k2);
    if (i3 < e3 || j3 < f3)
        merge_branchless(a + i3, e3 - i3, b + j3, f3 - j3, out + k3);
}

/* ---------------- 对外入口 ---------------- */

/* 逐元素插入版：原 p1_merge_sorted 的算法，用作加速比基线。 */
size_t p1_merge_pair_naive(const int *a, size_t na,
                           const int *b, size_t nb,
                           int *out) {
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

size_t p1_merge_pair(const int *a, size_t na,
                     const int *b, size_t nb,
                     int *out) {
    if (na == 0) {
        if (nb) memmove(out, b, nb * sizeof(int));
        return nb;
    }
    if (nb == 0) {
        memmove(out, a, na * sizeof(int));
        return na;
    }
    /* 两段已经首尾相接：直接整块拼接，不用逐个比。 */
    if (a[na - 1] <= b[0]) {
        memcpy(out, a, na * sizeof(int));
        memcpy(out + na, b, nb * sizeof(int));
        return na + nb;
    }
    if (b[nb - 1] < a[0]) {
        memcpy(out, b, nb * sizeof(int));
        memcpy(out + nb, a, na * sizeof(int));
        return na + nb;
    }
    if (na + nb >= (size_t)MERGE_CHUNKS * MERGE_CHUNK_MIN)
        merge_chunked(a, na, b, nb, out);
    else
        merge_branchless(a, na, b, nb, out);
    return na + nb;
}

size_t p1_merge_packed(const int *ab, size_t na, size_t nb, int *out) {
    return p1_merge_pair(ab, na, ab + na, nb, out);
}
