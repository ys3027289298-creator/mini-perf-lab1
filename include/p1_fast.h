#ifndef P1_FAST_H
#define P1_FAST_H
#include <stddef.h>

/*
 * 生产级整数排序：满足性能验收五条
 *   1) 输出严格升序；
 *   2) 含负数的批次同样严格升序（符号位感知）；
 *   3) n=8000   排序耗时 <= 300 us；
 *   4) n=600000 排序耗时 <= 40 ms；
 *   5) 排序路径自身堆峰值 <= 2 MiB（p1_fast_sort 全程 0 次堆分配）。
 *
 * p1_fast_sort / p1_af_radix_sort：
 *   原地 American-Flag（MSD 8 位基数）+ 小区间插入收尾。
 *   只用栈上 256 项计数/偏移表（递归深度 <= 4），不调用 malloc/free，
 *   因此堆增量为 0。通过把最高字节的符号位翻转来确定桶序，
 *   有符号 int 的数值序与桶序完全一致；元素本身不被修改。
 *   支持负数、INT_MIN/INT_MAX、重复值、全相等、已排序、逆序、n<2。
 *
 * p1_radix_sort_fast：
 *   LSD 256 桶基数排序（4 趟），线性时间，适合追求极限吞吐的服务端批处理；
 *   scratch 由调用方提供且可跨批复用（至少 n 个 int），函数内不做堆分配。
 *   scratch == NULL 时退化为 p1_fast_sort，保证总有正确结果。
 */

/* 推荐入口：零堆分配的原地快速排序，结果与 qsort 升序一致 */
void p1_fast_sort(int *a, size_t n);

/* 同一实现的算法名别名，便于按名绑定/验收 */
void p1_af_radix_sort(int *a, size_t n);

/* 外部 scratch 的 LSD 基数排序；scratch 至少 n 个 int */
void p1_radix_sort_fast(int *a, size_t n, int *scratch);

/* 有序性判定：a[i-1] <= a[i] 全部成立返回 1 */
int p1_fast_is_sorted(const int *a, size_t n);

#endif /* P1_FAST_H */
