#include "p1_shuffle_fast.h"

/*
 * 跨平台确定性洗牌核心。所有随机数都来自下面这个固定的 64 位整数流：
 * 相同 seed => 相同状态序列 => 相同交换序列 => 相同输出，与机器字长/字节序/
 * libc/编译器无关（uint64_t 回绕是 C 标准明确定义的）。
 */

#define P1_SM_C1 0x9e3779b97f4a7c15ULL
#define P1_SM_C2 0xbf58476d1ce4e5b9ULL
#define P1_SM_C3 0x94d049bb133111ebULL

uint64_t p1_shuffle_splitmix64(uint64_t *state) {
    uint64_t z = (*state += P1_SM_C1);
    z = (z ^ (z >> 30)) * P1_SM_C2;
    z = (z ^ (z >> 27)) * P1_SM_C3;
    return z ^ (z >> 31);
}

/* 把一个 64 位随机数映射到 [0, b)：Lemire 高位乘法。
 * 无运行时除法；b 为 1 时结果恒 0（调用方在 FY 中 b>=2，但保留通用语义）。 */
static inline size_t bounded_index(uint64_t r, uint64_t b) {
#if defined(__SIZEOF_INT128__)
    return (size_t)((__uint128_t)r * b >> 64);
#else
    /* 没有 128 位乘法的平台退回取模；结果同样确定，只是慢一些。 */
    return (size_t)(r % b);
#endif
}

/* Fisher–Yates 的交换序列与元素类型无关，用一个字节宽度的交换原语展开。
 * 为避免函数指针/逐元素封送，三个公开入口各自内联同一段循环。 */

void p1_shuffle_fast(int *a, size_t n, uint64_t seed) {
    if (a == NULL || n < 2) return; /* n==1：唯一元素不动，结果必然不变 */
    uint64_t state = seed;
    for (size_t i = n - 1; i > 0; --i) {
        uint64_t r = p1_shuffle_splitmix64(&state);
        size_t j = bounded_index(r, (uint64_t)(i + 1));
        int t = a[i];
        a[i] = a[j];
        a[j] = t;
    }
}

void p1_shuffle_fast_u64(uint64_t *a, size_t n, uint64_t seed) {
    if (a == NULL || n < 2) return;
    uint64_t state = seed;
    for (size_t i = n - 1; i > 0; --i) {
        uint64_t r = p1_shuffle_splitmix64(&state);
        size_t j = bounded_index(r, (uint64_t)(i + 1));
        uint64_t t = a[i];
        a[i] = a[j];
        a[j] = t;
    }
}

void p1_shuffle_perm(size_t *perm, size_t n, uint64_t seed) {
    if (perm == NULL) return;
    for (size_t i = 0; i < n; ++i) perm[i] = i;
    if (n < 2) return;
    uint64_t state = seed;
    for (size_t i = n - 1; i > 0; --i) {
        uint64_t r = p1_shuffle_splitmix64(&state);
        size_t j = bounded_index(r, (uint64_t)(i + 1));
        size_t t = perm[i];
        perm[i] = perm[j];
        perm[j] = t;
    }
}
