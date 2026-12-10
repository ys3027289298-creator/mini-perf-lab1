#ifndef FSORT_H
#define FSORT_H

#include <stddef.h>
#include <stdint.h>

/*
 * fsort —— 服务端批处理路径专用的高速 int32 排序内核（perf lab 2）。
 *
 * 设计约束（对应任务验收）：
 *   - 结果与标准升序逐值一致（int32 含负数、重复值、INT_MIN/MAX）；
 *   - 比较次数可计数：所有比较类决策都经过 fs_compare 计数入口，
 *     验收/基准表通过 fs_cmp_count() 读取；
 *   - 排序例程自身零堆分配（原地算法 + 栈上定长表），辅助堆占用为 0；
 *   - 小规模走计数 introsort（三数取中 + Lomuto 分区 + 插入收尾 +
 *     堆排兜底），大规模走原地 MSD American-flag 基数排序，
 *     因此 2k/20k/200k/1M 四点都有 O(n log n) 以内的比较量与线性搬运量。
 *
 * 线程模型：计数器是进程级全局量，服务端批处理单线程串行调用；
 * 每批排序前 fs_cmp_reset()，排序后 fs_cmp_count()。
 */

/* 对 a[0..n) 就地排成非降序。n==0/1 直接返回。
 * 生产主路径：有序探测 + 小数据插入 + 大批原地 MSD 基数。 */
void fs_sort_i32(int *a, size_t n);

/* 计数 introsort 参考内核（无有序快路径），供基准对照/复核。 */
void fs_introsort_i32(int *a, size_t n);

/* 比较计数复位 / 读取（一次 fs_sort_i32 内经由计数比较器的比较次数）。 */
void     fs_cmp_reset(void);
uint64_t fs_cmp_count(void);

/* 内核标识，写入基准表与 /api/health，便于核对部署的是哪条路径。 */
const char *fs_kernel_name(void);

/* C 层自检：内置多形态随机/边界数据与 qsort 对照，返回失败用例数（0 即通过）。 */
int fs_selfcheck(void);

#endif /* FSORT_H */
