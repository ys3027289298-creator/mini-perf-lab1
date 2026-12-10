#ifndef P1_FAST_H
#define P1_FAST_H
#include <stddef.h>

/*
 * 工程级排序：输入 int 数组就地排成升序，结果与 qsort 的升序完全一致。
 *
 * p1_introsort:  原地，不使用任何堆内存（O(log n) 栈），
 *                三向切分 + 中位数选枢轴 + 插入收尾 + 堆排深度兜底，最坏 O(n log n)。
 * p1_radix_sort_fast: LSD 基数排序（base 256，4 趟，符号位翻转处理负数），
 *                线性时间；scratch 由调用方提供并可跨批复用，函数内不做堆分配。
 *                scratch 需至少 n 个 int。
 *
 * 两个函数都处理：负数、重复值、n<2、全部相等、已排序、逆序。
 */
void p1_introsort(int *a, size_t n);
void p1_radix_sort_fast(int *a, size_t n, int *scratch);

/* 供测试/绑定复用的有序性判定与校验工具 */
int p1_fast_is_sorted(const int *a, size_t n);

#endif
