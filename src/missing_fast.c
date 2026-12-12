/*
 * 缺数查找快内核：XOR 消去 + 运行时 SIMD 分派。
 *
 * 详见 include/missing_fast.h 的契约与推导。三条内核路径的归约
 * 运算完全相同（逐元素 XOR），只是并行宽度和累加器数量不同，
 * 因此在任何 CPU 上结果逐位一致。
 */
#include "missing_fast.h"

#include <stdlib.h>
#include <string.h>

/* P(k) = 0 ^ 1 ^ ... ^ k，k 按 uint32 位模式解释。 */
static inline uint32_t xor_prefix_u32(uint32_t k) {
    switch (k & 3u) {
        case 0: return k;
        case 1: return 1u;
        case 2: return k + 1u;
        default: return 0u; /* k % 4 == 3 */
    }
}

/* 闭区间 [lo, hi] 内全部 int32 的位模式异或。对负数、跨零、
 * lo == INT_MIN 等边界都成立（按 2^32 位模式分段）。 */
static uint32_t xor_range_i32(int32_t lo, int32_t hi) {
    uint32_t l = (uint32_t)lo;
    uint32_t r = (uint32_t)hi;
    if (lo >= 0 || hi < 0) {
        /* 整段在非负半区，或整段在负半区：有符号区间与 uint32
         * 段 [l, r] 的顺序一致，直接用相邻前缀之差（异或）。 */
        return xor_prefix_u32(r) ^ xor_prefix_u32(l - 1u);
    }
    /* lo < 0 <= hi：位模式跨成两段 [l, 0xFFFFFFFF] 与 [0, r]。 */
    return xor_prefix_u32(0xFFFFFFFFu)
         ^ xor_prefix_u32(l - 1u)
         ^ xor_prefix_u32(r);
}

/* ---------------- 标量回退：4 路独立累加，打破单累加器依赖链 ---------------- */

static int missing_scalar(const int32_t *a, size_t n, int32_t lo, int32_t hi) {
    uint32_t x0 = 0, x1 = 0, x2 = 0, x3 = 0;
    size_t i = 0;
    for (; i + 16 <= n; i += 16) {
        x0 ^= (uint32_t)a[i + 0];  x0 ^= (uint32_t)a[i + 4];
        x0 ^= (uint32_t)a[i + 8];  x0 ^= (uint32_t)a[i + 12];
        x1 ^= (uint32_t)a[i + 1];  x1 ^= (uint32_t)a[i + 5];
        x1 ^= (uint32_t)a[i + 9];  x1 ^= (uint32_t)a[i + 13];
        x2 ^= (uint32_t)a[i + 2];  x2 ^= (uint32_t)a[i + 6];
        x2 ^= (uint32_t)a[i + 10]; x2 ^= (uint32_t)a[i + 14];
        x3 ^= (uint32_t)a[i + 3];  x3 ^= (uint32_t)a[i + 7];
        x3 ^= (uint32_t)a[i + 11]; x3 ^= (uint32_t)a[i + 15];
    }
    uint32_t xa = x0 ^ x1 ^ x2 ^ x3;
    for (; i < n; i++) xa ^= (uint32_t)a[i];
    return (int32_t)(xa ^ xor_range_i32(lo, hi));
}

/* ---------------- x86 SIMD ---------------- */

#if defined(__x86_64__) || defined(__i386__)
#include <immintrin.h>

__attribute__((target("avx2"), noinline))
static int missing_avx2(const int32_t *a, size_t n, int32_t lo, int32_t hi) {
    __m256i acc0 = _mm256_setzero_si256();
    __m256i acc1 = _mm256_setzero_si256();
    __m256i acc2 = _mm256_setzero_si256();
    __m256i acc3 = _mm256_setzero_si256();

    size_t i = 0;
    for (; i + 32 <= n; i += 32) {
        acc0 = _mm256_xor_si256(acc0,
            _mm256_loadu_si256((const __m256i *)(const void *)(a + i + 0)));
        acc1 = _mm256_xor_si256(acc1,
            _mm256_loadu_si256((const __m256i *)(const void *)(a + i + 8)));
        acc2 = _mm256_xor_si256(acc2,
            _mm256_loadu_si256((const __m256i *)(const void *)(a + i + 16)));
        acc3 = _mm256_xor_si256(acc3,
            _mm256_loadu_si256((const __m256i *)(const void *)(a + i + 24)));
    }
    __m256i acc = _mm256_xor_si256(
        _mm256_xor_si256(acc0, acc1),
        _mm256_xor_si256(acc2, acc3));

    uint32_t lanes[8] __attribute__((aligned(32)));
    _mm256_store_si256((__m256i *)(void *)lanes, acc);
    uint32_t xa = 0;
    for (int k = 0; k < 8; k++) xa ^= lanes[k];
    for (; i < n; i++) xa ^= (uint32_t)a[i];
    return (int32_t)(xa ^ xor_range_i32(lo, hi));
}

__attribute__((target("avx512f"), noinline))
static int missing_avx512(const int32_t *a, size_t n, int32_t lo, int32_t hi) {
    __m512i acc0 = _mm512_setzero_si512();
    __m512i acc1 = _mm512_setzero_si512();
    __m512i acc2 = _mm512_setzero_si512();
    __m512i acc3 = _mm512_setzero_si512();

    size_t i = 0;
    for (; i + 64 <= n; i += 64) {
        acc0 = _mm512_xor_si512(acc0,
            _mm512_loadu_si512((const void *)(a + i + 0)));
        acc1 = _mm512_xor_si512(acc1,
            _mm512_loadu_si512((const void *)(a + i + 16)));
        acc2 = _mm512_xor_si512(acc2,
            _mm512_loadu_si512((const void *)(a + i + 32)));
        acc3 = _mm512_xor_si512(acc3,
            _mm512_loadu_si512((const void *)(a + i + 48)));
    }
    __m512i acc = _mm512_xor_si512(
        _mm512_xor_si512(acc0, acc1),
        _mm512_xor_si512(acc2, acc3));

    uint32_t lanes[16] __attribute__((aligned(64)));
    _mm512_store_si512((void *)lanes, acc);
    uint32_t xa = 0;
    for (int k = 0; k < 16; k++) xa ^= lanes[k];
    for (; i < n; i++) xa ^= (uint32_t)a[i];
    return (int32_t)(xa ^ xor_range_i32(lo, hi));
}
#endif /* x86 */

/* ---------------- 独立参考：字节标记 ---------------- */

int p1_find_missing_marker(const int32_t *a, size_t n,
                           int32_t lo, int32_t hi, int *ok) {
    if (ok) *ok = 0;
    if (hi < lo) return 0;
    /* 宽度用 int64 差值，避免 hi-lo 在 int 域溢出（如 INT_MIN..INT_MAX）。 */
    uint64_t w = (uint64_t)((int64_t)hi - (int64_t)lo + 1);
    if (w > (uint64_t)SIZE_MAX) return 0;
    unsigned char *seen = (unsigned char *)calloc((size_t)w, 1);
    if (!seen) return 0;
    for (size_t i = 0; i < n; i++) {
        int64_t d = (int64_t)a[i] - (int64_t)lo;
        if (d >= 0 && (uint64_t)d < w) seen[(size_t)d] = 1;
    }
    int32_t r = lo;
    for (uint64_t i = 0; i < w; i++) {
        if (!seen[(size_t)i]) { r = (int32_t)((int64_t)lo + (int64_t)i); break; }
    }
    free(seen);
    if (ok) *ok = 1;
    return r;
}

/* ---------------- 运行时选择 ---------------- */

typedef int (*missing_kernel_fn)(const int32_t *, size_t, int32_t, int32_t);

static missing_kernel_fn g_kernel;
static const char *g_kernel_name = "scalar";

static void missing_autodetect(missing_kernel_fn *fn, const char **name) {
    *fn = missing_scalar;
    *name = "scalar";
#if defined(__x86_64__) || defined(__i386__)
#if defined(__GNUC__) || defined(__clang__)
    __builtin_cpu_init();
    if (__builtin_cpu_supports("avx512f")) {
        *fn = missing_avx512;
        *name = "avx512";
    } else if (__builtin_cpu_supports("avx2")) {
        *fn = missing_avx2;
        *name = "avx2";
    }
#endif
#endif
}

const char *p1_missing_force_kernel(const char *name) {
#if defined(__x86_64__) || defined(__i386__)
#if defined(__GNUC__) || defined(__clang__)
    __builtin_cpu_init();
    if (name && strcmp(name, "avx2") == 0 && __builtin_cpu_supports("avx2")) {
        g_kernel = missing_avx2;
        return g_kernel_name = "avx2";
    }
    if (name && strcmp(name, "avx512") == 0 && __builtin_cpu_supports("avx512f")) {
        g_kernel = missing_avx512;
        return g_kernel_name = "avx512";
    }
    if (name && strcmp(name, "scalar") == 0) {
        g_kernel = missing_scalar;
        return g_kernel_name = "scalar";
    }
#endif
#endif
    missing_autodetect(&g_kernel, &g_kernel_name); /* NULL 或不支持的宽度 */
    return g_kernel_name;
}

__attribute__((constructor))
static void missing_select_kernel(void) {
    missing_autodetect(&g_kernel, &g_kernel_name);
}

const char *p1_missing_kernel_name(void) {
    return g_kernel_name;
}

int p1_find_missing_fast(const int32_t *a, size_t n, int32_t lo, int32_t hi) {
    if (!g_kernel) missing_autodetect(&g_kernel, &g_kernel_name);
    return g_kernel(a, n, lo, hi);
}
