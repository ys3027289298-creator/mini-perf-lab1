#ifndef PERF1_SORT_FAST_H
#define PERF1_SORT_FAST_H
#include <stddef.h>

/*
 * 工程级整数排序：把 int 数组就地排成升序，结果与 qsort 的升序逐元素一致。
 *
 * 两条入口，同一套内核：
 *
 *   p1_sort_fast(a, n)
 *     自管理工作缓冲，调用方什么都不用准备。缓冲容量有硬上限
 *     （SORT_FAST_SCRATCH_CAP 个 int，约 312 KiB），因此排序期间的
 *     原生堆峰值有界且远低于 500 KiB：
 *       - n 能整块放进缓冲：4 趟 base-256 LSD 基数排序，线性时间；
 *       - n 超过缓冲：切成两个不超过缓冲的块，各跑 LSD，再用 O(1)
 *         额外空间的旋转归并合成；全程不再申请第二块大内存。
 *
 *   p1_sort_fast_with(a, n, scratch, cap)
 *     scratch 由调用方提供（常驻、可跨批复用），函数内部一次 malloc 都不做，
 *     适合服务端热路径。语义与 p1_sort_fast 完全相同。
 *
 * 正确性覆盖：负数（符号位翻转）、重复值、n<2、全相等、已升序、逆序、
 * INT_MIN/INT_MAX。已升序的输入输出与原输入逐个相等（稳定恒等）。
 */

/* 工作缓冲上限（元素个数）。80000 * 4B = 320000B ≈ 312.5 KiB < 500 KiB。 */
#define SORT_FAST_SCRATCH_CAP ((size_t)80000)

/* 自管理缓冲版本：排序期间堆峰值 <= SORT_FAST_SCRATCH_CAP * sizeof(int)。 */
void p1_sort_fast(int *a, size_t n);

/* 注入缓冲版本：零堆分配；scratch 至少能容纳 min(n, SORT_FAST_SCRATCH_CAP) 个 int。 */
void p1_sort_fast_with(int *a, size_t n, int *scratch, size_t cap);

/* 有序性校验，供测试复用。 */
int p1_sort_fast_is_sorted(const int *a, size_t n);

#endif
