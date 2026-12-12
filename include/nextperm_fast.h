#ifndef NEXTPERM_FAST_H
#define NEXTPERM_FAST_H
#include <stddef.h>

/* 16 元素专用内核：就地求字典序下一个排列。
 * 存在更大的排列时返回 1；输入非递增（已是最后一个排列）时返回 0，数组不动。 */
int np_next_permutation_16(int *a);

/* 通用规模，语义同上。 */
int np_next_permutation(int *a, size_t n);

/* 批量入口：rows 是连续存放的 count 行、每行 16 个 int。
 * 逐行求下一个排列，返回前进的行数。 */
size_t np_next_permutation_batch16(int *rows, size_t count);

/* 朴素参考实现，保留用于对拍与基线。 */
int np_next_permutation_ref(int *a, size_t n);

#endif
