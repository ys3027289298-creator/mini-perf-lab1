#include "diff_fast.h"

/*
 * 集合差快内核：两个升序序列各一根指针，单趟归并。
 *
 * 关键点是“整段相等值一起跳过”，这是集合语义与朴素多重集语义的分界：
 *   - a[i] < b[j]：b 里没有这个值，输出一次，跳过 a 中该值的整段重复；
 *   - a[i] > b[j]：推进 j（b 中更小的值对后续判定无意义）；
 *   - 相等：该值属于 b，两段重复一起跳过，不输出。
 * 每个元素至多被访问一次，复杂度 O(na + nb)，全程无内存分配。
 *
 * 输出天然升序且无重复；out 与 a/b 不别名（与仓库其他集合例程一致）。
 */
size_t p1_diff_sorted_fast(const int *a, size_t na,
                           const int *b, size_t nb, int *out) {
    size_t i = 0, j = 0, m = 0;
    while (i < na) {
        int v = a[i];
        if (j >= nb || v < b[j]) {
            out[m++] = v;
            do { i++; } while (i < na && a[i] == v);   /* 跳过 a 的重复段 */
        } else if (v > b[j]) {
            j++;
        } else {                                       /* v == b[j]，命中 b */
            do { i++; } while (i < na && a[i] == v);
            do { j++; } while (j < nb && b[j] == v);
        }
    }
    return m;
}

/*
 * 朴素基线：多重集逐个配对（src/perf1.c 原实现，原样搬来对拍）。
 * a 中同一值比 b 多出来的副本会被逐个写出，因此含重复输入时结果可能带重复，
 * 这正是本次要修掉的行为；函数保留只为正确性对拍与性能基线。
 */
size_t p1_diff_sorted_naive(const int *a, size_t na,
                            const int *b, size_t nb, int *out) {
    size_t i = 0, j = 0, m = 0;
    while (i < na) {
        if (j < nb && b[j] < a[i]) j++;
        else if (j < nb && b[j] == a[i]) { i++; j++; }
        else out[m++] = a[i++];
    }
    return m;
}
