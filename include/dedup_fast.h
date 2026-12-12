#ifndef DEDUP_FAST_H
#define DEDUP_FAST_H
#include <stddef.h>

/*
 * 稳定去重（保留每个值第一次出现的位置与相对顺序）。
 *
 * 去重结果满足：
 *   - 输出里没有重复值；
 *   - 输出是输入的一个子序列（顺序与输入一致）；
 *   - 输入本来就没有重复时，输出与输入逐元素相同；
 *   - 全部元素相同时，输出只有一个元素。
 *
 * 时间 O(n)、附加内存 O(n)，单线程、无全局状态（每次调用自行申请/释放缓冲，
 * 所以可在多线程里对不同的输出区同时调用）。
 */
size_t p1_dedup_stable_fast(const int *a, size_t n, int *out);

/* 释放跨调用复用的工作缓冲（约 78 MB @ n=600 万）。进程退出前调用一次即可；
 * 不调用也会在下次调用时继续复用。 */
void p1_dedup_stable_release(void);

#endif
