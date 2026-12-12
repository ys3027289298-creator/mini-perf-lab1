#ifndef SORT_FAST_H
#define SORT_FAST_H
#include <stddef.h>

/*
 * sort_fast —— 大规模 int 整批升序的高速内核
 *
 * 题面五条：
 *   1) 排完是升序；
 *   2) 结果与输入的值多重集逐个相等（不丢、不增、不改值）；
 *   3) 重复值一个不少；
 *   4) 全部相同时近乎不花时间（单遍识别已有序后直接返回）；
 *   5) 27_000_000 与 54_000_000 两档单次调用都不超过 8 秒。
 *
 * 实现：翻符号位把 int32 数值序映射成 uint32 字典序后，
 * 原地 8 位 MSD 基数排序（American Flag 换位），小桶插入收尾；
 * 零堆分配、确定性、不依赖任何 CPU 指令集扩展。
 */

/* 就地升序排序 int 数组；n 为元素个数，n==0/1 直接返回。 */
void p1_fast_sort(int *a, size_t n);

/* 与 p1_fast_sort 同语义的参考实现（普通三路快排风格的调优 introsort），
 * 只供测试对拍，不作为性能路径。 */
void p1_fast_sort_ref(int *a, size_t n);

/* 仅供基准/测试读取内核参数：当前插入排序收尾阈值。 */
int  p1_fast_cutoff(void);

#endif /* SORT_FAST_H */
