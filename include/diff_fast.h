#ifndef DIFF_FAST_H
#define DIFF_FAST_H
#include <stddef.h>

/*
 * 有序序列的集合差（set difference）：
 *   结果 = {x | x 出现在 a 中且不出现在 b 中}，去重后按升序写出。
 * 输入 a、b 均为升序（允许重复），out 容量至少为 na（上界，见下）。
 * 单趟 O(na + nb)，不分配内存，返回写出的元素个数。
 *
 * 关于容量上界：结果是 a 的不同值子集，故 m <= na；
 * 调用方按 na + nb 分配（两序列长度之和）天然够用。
 *
 * 与 p1_diff_sorted_naive 的区别：朴素版按多重集逐个配对，
 * a 中同一个值出现 k 次、b 中只出现 1 次时会输出 k-1 个重复值；
 * 本实现是集合语义，同一值最多输出一次。
 */
size_t p1_diff_sorted_fast(const int *a, size_t na,
                           const int *b, size_t nb, int *out);

/* 旧的多重集逐个配对版本，保留作对拍与基线 */
size_t p1_diff_sorted_naive(const int *a, size_t na,
                            const int *b, size_t nb, int *out);

#endif
