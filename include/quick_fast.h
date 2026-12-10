#ifndef QUICK_FAST_H
#define QUICK_FAST_H
#include <stddef.h>

/*
 * qf_quick_sort —— 服务端批处理路径使用的生产级快排内核。
 *
 * 与 lab1 里“每层 malloc 两个 n 等大数组”的教学版 p1_quick_sort 不同：
 *   - 完全原地：分区只交换元素，内核函数体内 0 次堆分配；
 *   - 中位三选 pivot + Hoare 双侧分区（相等元素也交换）：已升序、完全逆序
 *     与重复值多的窄域数据都保持均衡分割，不会退化成 O(n^2)；
 *   - Introsort 兜底：递归深度超过 2*log2(n) 时当前区间改原地堆排，
 *     保证最坏 O(n log n)，对抗性输入也有硬上界；
 *   - 小区间插入排序收尾、小侧递归大侧尾循环，降低常数与栈深。
 *
 * 排序语义与 qsort / Python sorted 一致：a[0..n) 就地排成非降序。
 */
void qf_quick_sort(int *a, size_t n);

/* 算法标识，落 SQLite 基准表 engine 列时使用。 */
const char *qf_engine_name(void);

#endif /* QUICK_FAST_H */
