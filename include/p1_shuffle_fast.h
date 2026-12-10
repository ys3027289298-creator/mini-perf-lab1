#ifndef P1_SHUFFLE_FAST_H
#define P1_SHUFFLE_FAST_H
#include <stddef.h>
#include <stdint.h>

/*
 * 确定性种子洗牌（服务端采样路径的统一实现）。
 *
 * 事故根因：旧采样路径的洗牌结果依赖进程内随机源 / 每位置重新取全量随机步，
 * 同一个种子在同一台机器跑两次都不同，换机器（libc/语言运行时 RNG 不同）
 * 又是另一套；上游按洗牌结果分片，导致同一批数据两次落到不同分片，下游对不上。
 *
 * 本模块把洗牌定义成一个与环境无关的纯整数过程，任何机器、任何编译器、
 * 任何进程里，只要 (seed, n, 输入序列) 相同，输出逐元素相同：
 *
 *   1. PRNG 用 SplitMix64（状态就是 seed，64 位回绕运算全部由 C 标准定义）；
 *   2. 洗牌用 Fisher–Yates（Knuth）：i 从 n-1 递减到 1，
 *      每步只在 [0, i]（剩余区间，长度 b=i+1，逐档缩小）里取一个下标 j，
 *      交换 a[i] 与 a[j]；不是旧实现那种每位置都在 [0, n) 取全量步的朴素交换；
 *   3. [0, b) 下标用 Lemire 高位乘法映射 j = (uint64)((__uint128)r * b >> 64)，
 *      避免运行时除法，桶计数差不超过 1（偏置 < 2^-64 量级，分片均匀性足够）；
 *   4. 不调用 rand/random、不读时间、不读指针/地址、没有全局可变状态、不做堆分配。
 *
 * 因为每步只是交换，n-1 次交换后数组必然是输入的一个排列：每个元素出现且仅出现一次。
 * 边界：n == 0 直接返回；n == 1 不做任何写操作，唯一元素原样不变。
 */

/* 对 int 数组就地做确定性 Fisher–Yates 洗牌。 */
void p1_shuffle_fast(int *a, size_t n, uint64_t seed);

/* 同上，元素为 uint64_t（服务端 64 位 ID 批可用）。 */
void p1_shuffle_fast_u64(uint64_t *a, size_t n, uint64_t seed);

/* 生成 [0, n) 的一个确定性排列写入 perm（调用方提供至少 n 个 size_t），
 * 等价于先令 perm[i] = i 再跑与 p1_shuffle_fast 完全相同的交换序列。 */
void p1_shuffle_perm(size_t *perm, size_t n, uint64_t seed);

/* 规范参考实现的单步 SplitMix64 推进（供测试/对拍复用；一般业务不要直接用）。 */
uint64_t p1_shuffle_splitmix64(uint64_t *state);

#endif /* P1_SHUFFLE_FAST_H */
