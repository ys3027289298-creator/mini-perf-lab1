#ifndef PERF1_TOPK_H
#define PERF1_TOPK_H
#include <stddef.h>

/*
 * 取前 k 大，结果按降序写入 out，返回实际写出的元素个数
 * （n < k 时返回 n；k == 0 或 n == 0 时返回 0）。
 *
 * 有界小顶堆：O(n log k)，额外堆空间仅 k 个 int，只读输入、
 * 不修改 a 的原始顺序；结果与把 a 完整排序后取前 k 个完全一致
 * （含重复值的多重集语义）。
 */
size_t p1_top_k_fast(const int *a, size_t n, int *out, size_t k);

#endif
