#ifndef P1_MERGE_FAST_H
#define P1_MERGE_FAST_H
#include <stddef.h>

/*
 * 两段有序序列归并（工程级实现）。
 *
 * 输入 a[0..na)、b[0..nb) 各自升序；输出 out 接收 na+nb 个元素，整体升序。
 * 相等元素取 a 中的那个（稳定，与逐元素归并 a[i] <= b[j] 的口径完全一致）。
 * 时间复杂度 O(na+nb)，合并本身不做任何堆分配。
 *
 * out 不得与 a、b 重叠（三块缓冲区彼此独立）。
 * na 或 nb 为 0 都合法；两者都为 0 时 out 可以传 NULL。
 */
size_t p1_merge_pair(const int *a, size_t na,
                     const int *b, size_t nb,
                     int *out);

/*
 * 两段紧挨着放在同一块缓冲里的便捷版本：a = ab[0..na)，
 * b = ab[na..na+nb)，结果写进 out。只把一块打包缓冲交给 C，
 * 对应 Python 侧"两段整批一次封送"的路径。
 */
size_t p1_merge_packed(const int *ab, size_t na, size_t nb, int *out);

/* 合并序列在名次 m 处的切分：a 侧取 i 个，b 侧取 m-i 个。
 * 并行归并用它切段；对任意 m 都与整段归并逐元素一致。 */
size_t p1_merge_split_rank(const int *a, size_t na, const int *b, size_t nb,
                           size_t m);

/* 逐元素插入版，仅作加速比基线，不要用在热路径上。 */
size_t p1_merge_pair_naive(const int *a, size_t na,
                           const int *b, size_t nb,
                           int *out);

#endif
