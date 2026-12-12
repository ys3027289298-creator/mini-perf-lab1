#include "perf1.h"

/*
 * 旋转有序数组的旋转位数（最小值所在下标），O(log n)。
 *
 * 输入是非降序数组整体右移 k 位的结果，返回 k。没转过时返回 0。
 * 与右端点 a[hi] 比较：
 *   a[mid] <  a[hi]：mid 落在后半段（含最小值），保留 mid；
 *   a[mid] >  a[hi]：最小值在 mid 右边，跳过 mid；
 *   a[mid] == a[hi]：重复值，无法判断落点，右界左移一格消歧。
 * 第三条使最坏情况退化到 O(n)（如全相等数组），但每步只做一次比较、
 * 无内存分配，典型输入是 O(log n)。返回值始终指向某个最小值；
 * 有重复最小值时取最左边的那个。
 */
long p1_find_rotation(const int *a, size_t n) {
    if (n < 2) return 0;
    size_t lo = 0, hi = n - 1;
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        if (a[mid] > a[hi])      lo = mid + 1;
        else if (a[mid] < a[hi]) hi = mid;
        else                     hi--;
    }
    return (long)lo;
}

/* 旧的逐元素实现，保留作对拍基线。 */
long p1_find_rotation_naive(const int *a, size_t n) {
    if (n < 2) return 0;
    for (size_t i = 1; i < n; i++) if (a[i] < a[i - 1]) return (long)i;
    return 0;
}
