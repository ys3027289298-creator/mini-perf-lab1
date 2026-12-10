#ifndef PERF1_FAST_H
#define PERF1_FAST_H
#include <stddef.h>

/*
 * 生产路径的整批排序（服务端查询批数据 → 排完回前端）。
 *
 *   p1_sort_fast：原地、升序、零堆分配、O(n) 量级。
 *     输入只有 32 位 int；任意分布（含逆序、全相等、INT_MIN..INT_MAX）
 *     排完都是升序。只使用 O(log range) 的递归栈，不 malloc。
 *
 *   p1_sort_fast_is_sorted：O(n) 校验结果升序，给验收脚本/服务端自检用。
 */
void p1_sort_fast(int *a, size_t n);
int  p1_sort_fast_is_sorted(const int *a, size_t n);

#endif
