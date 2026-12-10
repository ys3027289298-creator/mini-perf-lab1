/* 两段归并的并行包装：按输出名次切成 N 段，各线程独立归并一段。
 *
 * 切分点用与单线程版本相同的名次二分，所以并行结果与串行实现逐元素一致。
 * 只在两段合计够大时才开线程；小批量仍走单线程，避免线程开销。
 *
 * 线程与临时结构复用：BatchMerger 常驻，每批不再新建线程池与任务表；
 * 工作数组是调用方自带的，函数内只做 pthread_create/join，不做堆分配。
 */
#ifndef P1_MERGE_PAR_H
#define P1_MERGE_PAR_H

#include <stddef.h>

/* 返回 1 表示走并行路径并已写完 out；返回 0 表示当前条件下不应并行，
 * 调用方应退回 p1_merge_pair。threads 是期望线程数（上限由实现截断）。 */
int p1_merge_pair_par(const int *a, size_t na,
                      const int *b, size_t nb,
                      int *out, int threads);

/* 并行归并的下限：合计元素少于它时开线程不划算。 */
#define P1_MERGE_PAR_MIN (1u << 20)

#endif
