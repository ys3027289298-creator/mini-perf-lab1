#ifndef COUNT_FAST_H
#define COUNT_FAST_H

#include <stddef.h>
#include <stdint.h>

/*
 * 数 a[0..n) 中落在闭区间 [lo, hi] 里的元素个数。
 *
 * 单趟、无分支、无分配，结果与逐个比较完全一致。
 * 语义：n == 0 或 lo > hi 时返回 0。
 *
 * 内核在加载时按 CPU 能力选择：AVX-512F / AVX2 / 标量，
 * 三条路径的判定式相同，只是并行宽度不同。
 */
size_t cf_count_range_i32(const int32_t *a, size_t n, int32_t lo, int32_t hi);

/* 故意逐元素比较的参考实现，用于对拍与基线对比。 */
size_t cf_count_range_naive(const int32_t *a, size_t n, int32_t lo, int32_t hi);

/* 当前选中的内核名："avx512" / "avx2" / "scalar"。 */
const char *cf_count_kernel_name(void);

/*
 * 测试用：强制使用指定内核（"avx512" / "avx2" / "scalar"）。
 * 传 NULL 或本机不支持的宽度时恢复运行时自动选择。返回实际内核名。
 */
const char *cf_count_force_kernel(const char *name);

#endif
