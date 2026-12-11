/*
 * 区间计数快内核：数 int32 数组里落在闭区间 [lo, hi] 的元素个数。
 *
 * 判定式（无分支）：
 *     (uint32_t)x - (uint32_t)lo <= (uint32_t)hi - (uint32_t)lo
 * 在 lo <= hi 时与 lo <= x <= hi 完全等价——无符号回绕把负数、跨零、
 * 全整数域都统一处理，不需要对每个元素做两次有符号比较。
 *
 * 三个内核的判定式相同，只是并行宽度不同，按 CPU 能力在加载时选定：
 *   - AVX-512F：一次 16 个 int32，掩码比较 + popcount 累加
 *   - AVX2：一次 8 个 int32，无符号 min 比较，掩码当 -1 累加
 *   - 标量：4 路独立累加器
 *
 * 内核函数体不分配内存、不读写数据以外的东西；各条路径结果与
 * cf_count_range_naive 逐位相同。
 */
#include "count_fast.h"

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

size_t cf_count_range_naive(const int32_t *a, size_t n, int32_t lo, int32_t hi) {
    size_t c = 0;
    for (size_t i = 0; i < n; i++) {
        if (a[i] >= lo && a[i] <= hi) c++;
    }
    return c;
}

/* ---------------- 标量回退 ---------------- */

static size_t count_scalar(const int32_t *a, size_t n, int32_t lo, int32_t hi) {
    const uint32_t l = (uint32_t)lo;
    const uint32_t d = (uint32_t)hi - l;
    size_t c0 = 0, c1 = 0, c2 = 0, c3 = 0;
    size_t i = 0;
    for (; i + 4 <= n; i += 4) {
        c0 += ((uint32_t)a[i + 0] - l) <= d;
        c1 += ((uint32_t)a[i + 1] - l) <= d;
        c2 += ((uint32_t)a[i + 2] - l) <= d;
        c3 += ((uint32_t)a[i + 3] - l) <= d;
    }
    size_t c = c0 + c1 + c2 + c3;
    for (; i < n; i++) c += ((uint32_t)a[i] - l) <= d;
    return c;
}

/* ---------------- x86 SIMD ---------------- */

#if defined(__x86_64__) || defined(__i386__)
#include <immintrin.h>

__attribute__((target("avx2"), noinline))
static size_t count_avx2(const int32_t *a, size_t n, int32_t lo, int32_t hi) {
    const uint32_t d = (uint32_t)hi - (uint32_t)lo;
    const __m256i vlo = _mm256_set1_epi32(lo);
    const __m256i vd = _mm256_set1_epi32((int32_t)d);
    __m256i acc0 = _mm256_setzero_si256();
    __m256i acc1 = _mm256_setzero_si256();
    __m256i acc2 = _mm256_setzero_si256();
    __m256i acc3 = _mm256_setzero_si256();

    size_t i = 0;
    for (; i + 32 <= n; i += 32) {
        __m256i x0 = _mm256_loadu_si256((const __m256i *)(const void *)(a + i + 0));
        __m256i x1 = _mm256_loadu_si256((const __m256i *)(const void *)(a + i + 8));
        __m256i x2 = _mm256_loadu_si256((const __m256i *)(const void *)(a + i + 16));
        __m256i x3 = _mm256_loadu_si256((const __m256i *)(const void *)(a + i + 24));
        __m256i t0 = _mm256_sub_epi32(x0, vlo);
        __m256i t1 = _mm256_sub_epi32(x1, vlo);
        __m256i t2 = _mm256_sub_epi32(x2, vlo);
        __m256i t3 = _mm256_sub_epi32(x3, vlo);
        /* t <= d  <=>  min_epu32(t, d) == t；真掩码是 0xFFFFFFFF = -1 */
        __m256i m0 = _mm256_cmpeq_epi32(_mm256_min_epu32(t0, vd), t0);
        __m256i m1 = _mm256_cmpeq_epi32(_mm256_min_epu32(t1, vd), t1);
        __m256i m2 = _mm256_cmpeq_epi32(_mm256_min_epu32(t2, vd), t2);
        __m256i m3 = _mm256_cmpeq_epi32(_mm256_min_epu32(t3, vd), t3);
        acc0 = _mm256_sub_epi32(acc0, m0);
        acc1 = _mm256_sub_epi32(acc1, m1);
        acc2 = _mm256_sub_epi32(acc2, m2);
        acc3 = _mm256_sub_epi32(acc3, m3);
    }
    acc0 = _mm256_add_epi32(_mm256_add_epi32(acc0, acc1),
                            _mm256_add_epi32(acc2, acc3));

    uint32_t lanes[8] __attribute__((aligned(32)));
    _mm256_storeu_si256((__m256i *)(void *)lanes, acc0);
    size_t c = 0;
    for (int k = 0; k < 8; k++) c += lanes[k];
    for (; i < n; i++) c += ((uint32_t)a[i] - (uint32_t)lo) <= d;
    return c;
}

__attribute__((target("avx512f"), noinline))
static size_t count_avx512(const int32_t *a, size_t n, int32_t lo, int32_t hi) {
    const uint32_t d = (uint32_t)hi - (uint32_t)lo;
    const __m512i vlo = _mm512_set1_epi32(lo);
    const __m512i vd = _mm512_set1_epi32((int32_t)d);

    /* 无符号 t <= d：VPCMPUD，得到 16 位掩码，popcount 即命中数 */
    size_t c0 = 0, c1 = 0, c2 = 0, c3 = 0;
    size_t i = 0;
    for (; i + 64 <= n; i += 64) {
        __m512i x0 = _mm512_loadu_si512((const void *)(a + i + 0));
        __m512i x1 = _mm512_loadu_si512((const void *)(a + i + 16));
        __m512i x2 = _mm512_loadu_si512((const void *)(a + i + 32));
        __m512i x3 = _mm512_loadu_si512((const void *)(a + i + 48));
        c0 += (size_t)__builtin_popcount(
            (unsigned)_mm512_cmple_epu32_mask(_mm512_sub_epi32(x0, vlo), vd));
        c1 += (size_t)__builtin_popcount(
            (unsigned)_mm512_cmple_epu32_mask(_mm512_sub_epi32(x1, vlo), vd));
        c2 += (size_t)__builtin_popcount(
            (unsigned)_mm512_cmple_epu32_mask(_mm512_sub_epi32(x2, vlo), vd));
        c3 += (size_t)__builtin_popcount(
            (unsigned)_mm512_cmple_epu32_mask(_mm512_sub_epi32(x3, vlo), vd));
    }
    size_t c = c0 + c1 + c2 + c3;
    for (; i < n; i++) c += ((uint32_t)a[i] - (uint32_t)lo) <= d;
    return c;
}
#endif /* x86 */

/* ---------------- 运行时选择 ---------------- */

typedef size_t (*cf_kernel_fn)(const int32_t *, size_t, int32_t, int32_t);

static cf_kernel_fn g_kernel;
static const char *g_kernel_name = "scalar";

/* 运行时探测，选最宽的一条可用路径 */
static void cf_autodetect(cf_kernel_fn *fn, const char **name) {
    *fn = count_scalar;
    *name = "scalar";
#if defined(__x86_64__) || defined(__i386__)
#if defined(__GNUC__) || defined(__clang__)
    __builtin_cpu_init();
    if (__builtin_cpu_supports("avx512f")) {
        *fn = count_avx512;
        *name = "avx512";
    } else if (__builtin_cpu_supports("avx2")) {
        *fn = count_avx2;
        *name = "avx2";
    }
#endif
#endif
}

/* 测试用：强制某个已编译内核；传 NULL 或该宽度不可用时恢复自动选择。
 * 返回实际选中的内核名。 */
const char *cf_count_force_kernel(const char *name) {
#if defined(__x86_64__) || defined(__i386__)
#if defined(__GNUC__) || defined(__clang__)
    __builtin_cpu_init();
    if (name && strcmp(name, "avx2") == 0 && __builtin_cpu_supports("avx2")) {
        g_kernel = count_avx2;
        return g_kernel_name = "avx2";
    }
    if (name && strcmp(name, "avx512") == 0 && __builtin_cpu_supports("avx512f")) {
        g_kernel = count_avx512;
        return g_kernel_name = "avx512";
    }
    if (name && strcmp(name, "scalar") == 0) {
        g_kernel = count_scalar;
        return g_kernel_name = "scalar";
    }
#else
    (void)name;
#endif
#else
    (void)name;
#endif
    cf_autodetect(&g_kernel, &g_kernel_name); /* NULL 或不支持的宽度 */
    return g_kernel_name;
}

__attribute__((constructor))
static void cf_select_kernel(void) {
    cf_autodetect(&g_kernel, &g_kernel_name);
}

const char *cf_count_kernel_name(void) {
    return g_kernel_name;
}

size_t cf_count_range_i32(const int32_t *a, size_t n, int32_t lo, int32_t hi) {
    if (n == 0 || lo > hi) return 0;
    if (!g_kernel) cf_select_kernel(); /* 防止构造器未跑（静态链接等） */
    return g_kernel(a, n, lo, hi);
}
