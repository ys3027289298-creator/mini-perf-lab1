#ifndef MISSING_FAST_H
#define MISSING_FAST_H

#include <stddef.h>
#include <stdint.h>

/*
 * 缺数查找快内核（perf lab 1 的 p1_find_missing 优化版）。
 *
 * 契约（题面五条里的前提）：
 *   a[0..n) 是闭区间 [lo, hi] 中 n 个互不相同的 int32，
 *   区间宽度 w = hi - lo + 1 恰好等于 n + 1，即区间里恰有一个数 m 缺席。
 *
 * 算法：XOR 消去，单趟流式读入，O(n) 时间、O(1) 额外空间。
 *   XOR(lo..hi) ^ XOR(a[0..n)) == m
 * 区间中除 m 外的每个数在输入里恰好出现一次，而 XOR 自逆。
 * 所有运算按 uint32 位模式进行，负数与跨零区间不需要任何特殊分支，
 * 也不存在求和那样的整数溢出。
 *
 * 区间 XOR 用 0..k 前缀公式 O(1) 求出：
 *   P(k) = 0 ^ 1 ^ ... ^ k =
 *            k        k % 4 == 0
 *            1        k % 4 == 1
 *            k + 1    k % 4 == 2
 *            0        k % 4 == 3
 * 跨零区间 [lo < 0 <= hi] 的位模式是 [lo, 0xFFFFFFFF] 与 [0, hi]
 * 两段，分别套用相邻段公式后再异或。
 *
 * 内核在加载时按 CPU 能力分派 AVX-512F / AVX2 / 标量（4 路累加），
 * 不依赖 -march=native；函数体不分配内存。
 */

/* 契约成立时返回唯一缺失的数（按 int32 位模式还原为 int）。 */
int p1_find_missing_fast(const int32_t *a, size_t n, int32_t lo, int32_t hi);

/* 独立参考实现：字节标记法，O(w) 额外空间、两趟扫描，供对拍。
 * 不做契约假设：返回 [lo, hi] 中第一个没被标记的数；
 * lo > hi 或宽度超过 SIZE_MAX 时返回 0 并把 *ok（若非 NULL）置 0。 */
int p1_find_missing_marker(const int32_t *a, size_t n,
                           int32_t lo, int32_t hi, int *ok);

/* 当前选中的内核名："avx512" / "avx2" / "scalar"。 */
const char *p1_missing_kernel_name(void);

/* 测试用：强制指定内核（"avx512" / "avx2" / "scalar"）。
 * 传 NULL 或本机不支持的宽度时恢复运行时自动选择。返回实际内核名。 */
const char *p1_missing_force_kernel(const char *name);

#endif /* MISSING_FAST_H */
