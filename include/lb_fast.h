#ifndef LB_FAST_H
#define LB_FAST_H

#include <stddef.h>
#include <stdint.h>

/*
 * Perf Lab 2：有序表上的下界（lower_bound）与批量封送路径。
 *
 * 语义（与逐元素比较完全一致）：
 *   返回最小的下标 i，使得 a[i] >= key；
 *   若 key 大于所有元素，返回 n（末尾，即"落库位置 = 表长"）；
 *   空表返回 0。
 * 前置条件：a 指向的数组非降序（允许重复）。
 *
 * 三层接口：
 *   1. lb_lower_bound_i32        纯标量二分，无分配、无 SIMD 依赖，O(log n)；
 *   2. lb_lower_bound_batch_i32  对一批 key 做二分，一次 C 调用处理整批；
 *   3. lb_index_*                服务端索引路径：多级块目录（基准表的紧凑索引），
 *                                单查/批量都走目录收敛 + 块内精确扫描（AVX2 加速，
 *                                无 AVX2 时自动回退标量）。
 *
 * 位置一律用 uint64_t 输出，兼容 n 到 2^63-1（本任务规模上限 1e8）。
 */

/* 直接二分（最快的通用标量实现，分支尽量编译为 cmov）。 */
size_t lb_lower_bound_i32(const int *a, size_t n, int key);

/* 批量直接二分：out[k] = lb_lower_bound_i32(a, n, keys[k])。
 * 函数内不做任何堆分配；out 至少容纳 m 个 uint64_t。 */
void lb_lower_bound_batch_i32(const int *a, size_t n,
                              const int *keys, size_t m, uint64_t *out);

typedef struct lb_index lb_index_t;

/* 基于有序基准表构建索引。
 * 内部复制一份对齐的表（索引自包含，调用方随后即可释放自己的数组），
 * 并建立两级块最大值目录。构建 O(n)，索引额外内存约 n/32 个 int
 * （一级目录）+ n/(32*64) 个 int（二级目录）。
 * 失败（OOM）返回 NULL。 */
lb_index_t *lb_index_build_i32(const int *a, size_t n);

/* 释放索引（含内部表副本与目录）。NULL 安全。 */
void lb_index_free(lb_index_t *ix);

/* 索引路径单查，语义同 lb_lower_bound_i32。 */
size_t lb_index_lower_bound(const lb_index_t *ix, int key);

/* 索引路径批量查：一次 C 调用处理整批 key，结果写入 out。
 * 内部分块做"先收敛目录并预取基准块、再块内精确扫描"，
 * 以显式内存级并行掩盖大表的缓存/内存延迟；函数内仅使用栈上小块，
 * 不做堆分配。 */
void lb_index_batch_i32(const lb_index_t *ix,
                        const int *keys, size_t m, uint64_t *out);

/* 诊断信息 */
size_t lb_index_n(const lb_index_t *ix);          /* 基准表长度 */
size_t lb_index_dir_bytes(const lb_index_t *ix);  /* 两级目录占用字节（不含表副本） */
size_t lb_index_table_bytes(const lb_index_t *ix);/* 内部表副本占用字节 */

#endif /* LB_FAST_H */
