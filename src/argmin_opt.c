/*
 * argmin 优化实现：运行时分派 AVX-512 / AVX2 / 标量 + 常驻线程池。
 *
 * 设计要点：
 *  - 基线慢在循环携带的地址依赖（每轮回载 a[best]，best 又依赖上一轮结果），
 *    乱序执行被钉死。这里把"当前最小值"留在向量寄存器，绝不回载内存。
 *  - SIMD 每 lane 独立追踪 (值, 下标)，严格小于才更新，天然保留最先出现的并列。
 *  - 下标用 64 位，2 亿元素也不溢出。
 *  - 常驻线程池 + 双屏障，首次调用建池，之后无 pthread_create 开销。
 *  - 运行时 CPUID 探测，AVX-512 / AVX2 / 标量三级回退。
 */
#include "perf1.h"

#include <limits.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#if defined(__x86_64__) || defined(__i386__)
#include <immintrin.h>
#include <cpuid.h>
#endif

/* ------------------------------------------------------------------ */
/* 标量回退：值留在寄存器，无内存回载，编译器生成 cmov，无数据分支      */
/* ------------------------------------------------------------------ */
static long argmin_scalar(const int *a, size_t n) {
    if (n == 0) return -1;
    int bv = a[0];
    long bi = 0;
    for (size_t i = 1; i < n; i++) {
        int v = a[i];
        int take = (v < bv);
        bv = take ? v : bv;
        bi = take ? (long)i : bi;
    }
    return bi;
}

#if defined(__x86_64__) || defined(__i386__)

/* ------------------------------------------------------------------ */
/* AVX2：8 路 lane，4 路展开。值与下标均 32 位（下标 < 2^31，2 亿元素安全）。
 * 下标模型：base[lane] 记录该 lane 最后一次命中最小值的块起点，
 * 绝对下标 = base + lane；严格小于才更新，天然保留最先出现的并列。 */
/* ------------------------------------------------------------------ */
__attribute__((target("avx2")))
static long argmin_avx2_chunk(const int *a, size_t n) {
    if (n == 0) return -1;
    const __m256i lane = _mm256_setr_epi32(0, 1, 2, 3, 4, 5, 6, 7);
    const __m256i INF = _mm256_set1_epi32(INT_MAX);
    __m256i vm0 = INF, vm1 = INF, vm2 = INF, vm3 = INF;
    __m256i bs0 = _mm256_setzero_si256(), bs1 = bs0, bs2 = bs0, bs3 = bs0;
    size_t i = 0;
    for (; i + 32 <= n; i += 32) {
        __m256i v0 = _mm256_loadu_si256((const __m256i *)(a + i));
        __m256i v1 = _mm256_loadu_si256((const __m256i *)(a + i + 8));
        __m256i v2 = _mm256_loadu_si256((const __m256i *)(a + i + 16));
        __m256i v3 = _mm256_loadu_si256((const __m256i *)(a + i + 24));
        __m256i m0 = _mm256_cmpgt_epi32(vm0, v0);
        __m256i m1 = _mm256_cmpgt_epi32(vm1, v1);
        __m256i m2 = _mm256_cmpgt_epi32(vm2, v2);
        __m256i m3 = _mm256_cmpgt_epi32(vm3, v3);
        vm0 = _mm256_blendv_epi8(vm0, v0, m0);
        vm1 = _mm256_blendv_epi8(vm1, v1, m1);
        vm2 = _mm256_blendv_epi8(vm2, v2, m2);
        vm3 = _mm256_blendv_epi8(vm3, v3, m3);
        bs0 = _mm256_blendv_epi8(bs0, _mm256_set1_epi32((int)i), m0);
        bs1 = _mm256_blendv_epi8(bs1, _mm256_set1_epi32((int)(i + 8)), m1);
        bs2 = _mm256_blendv_epi8(bs2, _mm256_set1_epi32((int)(i + 16)), m2);
        bs3 = _mm256_blendv_epi8(bs3, _mm256_set1_epi32((int)(i + 24)), m3);
    }
    /* 合并 4 路，严格小于换组、相等取小下标 */
    __m256i vmin = vm0, base = bs0;
    __m256i tv[3] = {vm1, vm2, vm3};
    __m256i tb[3] = {bs1, bs2, bs3};
    for (int k = 0; k < 3; k++) {
        __m256i lt = _mm256_cmpgt_epi32(vmin, tv[k]);
        __m256i eq = _mm256_cmpeq_epi32(vmin, tv[k]);
        __m256i idxa = _mm256_add_epi32(base, lane);
        __m256i idxb = _mm256_add_epi32(tb[k], lane);
        __m256i idxmin = _mm256_min_epi32(idxa, idxb);
        __m256i chosen = _mm256_blendv_epi8(idxmin, idxb, lt);
        vmin = _mm256_blendv_epi8(vmin, tv[k], lt);
        base = _mm256_blendv_epi8(base, _mm256_sub_epi32(chosen, lane),
                                  _mm256_or_si256(lt, eq));
    }
    for (; i + 8 <= n; i += 8) {
        __m256i v = _mm256_loadu_si256((const __m256i *)(a + i));
        __m256i m = _mm256_cmpgt_epi32(vmin, v);
        vmin = _mm256_blendv_epi8(vmin, v, m);
        base = _mm256_blendv_epi8(base, _mm256_set1_epi32((int)i), m);
    }
    _Alignas(64) int vals[8], idxs[8];
    _mm256_storeu_si256((__m256i *)vals, vmin);
    _mm256_storeu_si256((__m256i *)idxs, _mm256_add_epi32(base, lane));
    int bv = vals[0];
    int bi = idxs[0];
    for (int k = 1; k < 8; k++)
        if (vals[k] < bv || (vals[k] == bv && idxs[k] < bi)) { bv = vals[k]; bi = idxs[k]; }
    for (; i < n; i++)
        if (a[i] < bv) { bv = a[i]; bi = (int)i; }
    return (long)bi;
}

/* ------------------------------------------------------------------ */
/* AVX-512：16 路 lane，2 路展开；值 32 位、下标 64 位                  */
/* ------------------------------------------------------------------ */
__attribute__((target("avx512f,avx512bw,avx512dq,avx512vl")))
static long argmin_avx512_chunk(const int *a, size_t n) {
    if (n == 0) return -1;
    const __m512i INF32 = _mm512_set1_epi32(INT_MAX);
    const __m512i INF64 = _mm512_set1_epi64(LLONG_MAX);
    __m512i vm0 = INF32, vm1 = INF32;
    __m512i il0 = INF64, ih0 = INF64, il1 = INF64, ih1 = INF64;
    const __m512i offl = _mm512_setr_epi64(0, 1, 2, 3, 4, 5, 6, 7);
    const __m512i offh = _mm512_setr_epi64(8, 9, 10, 11, 12, 13, 14, 15);
    size_t i = 0;
    for (; i + 32 <= n; i += 32) {
        __m512i v0 = _mm512_loadu_si512((const void *)(a + i));
        __m512i v1 = _mm512_loadu_si512((const void *)(a + i + 16));
        __mmask16 m0 = _mm512_cmplt_epi32_mask(v0, vm0);
        __mmask16 m1 = _mm512_cmplt_epi32_mask(v1, vm1);
        vm0 = _mm512_mask_mov_epi32(vm0, m0, v0);
        vm1 = _mm512_mask_mov_epi32(vm1, m1, v1);
        __m512i b0 = _mm512_set1_epi64((long long)i);
        __m512i b1 = _mm512_set1_epi64((long long)(i + 16));
        il0 = _mm512_mask_mov_epi64(il0, (__mmask8)m0, _mm512_add_epi64(b0, offl));
        ih0 = _mm512_mask_mov_epi64(ih0, (__mmask8)(m0 >> 8), _mm512_add_epi64(b0, offh));
        il1 = _mm512_mask_mov_epi64(il1, (__mmask8)m1, _mm512_add_epi64(b1, offl));
        ih1 = _mm512_mask_mov_epi64(ih1, (__mmask8)(m1 >> 8), _mm512_add_epi64(b1, offh));
    }
    _Alignas(64) int vals[32];
    _Alignas(64) long long idxs[32];
    _mm512_storeu_si512(vals + 0, vm0);
    _mm512_storeu_si512(vals + 16, vm1);
    _mm512_storeu_si512(idxs + 0, il0);
    _mm512_storeu_si512(idxs + 8, ih0);
    _mm512_storeu_si512(idxs + 16, il1);
    _mm512_storeu_si512(idxs + 24, ih1);
    int bv = INT_MAX;
    long long bi = -1;
    for (int k = 0; k < 32; k++)
        if (vals[k] < bv || (vals[k] == bv && idxs[k] < bi)) { bv = vals[k]; bi = idxs[k]; }
    for (; i + 16 <= n; i += 16) {
        __m512i v = _mm512_loadu_si512((const void *)(a + i));
        _Alignas(64) int tv[16];
        _mm512_storeu_si512(tv, v);
        for (int k = 0; k < 16; k++)
            if (tv[k] < bv) { bv = tv[k]; bi = (long long)(i + (size_t)k); }
    }
    if (i < n) {
        __mmask16 m = (__mmask16)((1u << (n - i)) - 1u);
        __m512i v = _mm512_maskz_loadu_epi32(m, (const void *)(a + i));
        _Alignas(64) int tv[16];
        _mm512_storeu_si512(tv, v);
        for (int k = 0; (size_t)k < n - i; k++)
            if (tv[k] < bv) { bv = tv[k]; bi = (long long)(i + (size_t)k); }
    }
    return (long)bi;
}

/* 运行时 CPUID 特性探测；同时校验 OS 已启用对应扩展状态（XGETBV），
 * 否则只看 CPUID 位可能在未启用 AVX 的系统上触发非法指令。 */
static unsigned cpu_features(void) {
    static unsigned cached;
    if (cached) return cached;
    unsigned eax, ebx, ecx, edx;
    /* max leaf */
    __cpuid(0, eax, ebx, ecx, edx);
    unsigned maxleaf = eax;
    unsigned f = 0;
    if (maxleaf >= 1) {
        __cpuid(1, eax, ebx, ecx, edx);
        int osxsave = (ecx & (1u << 27)) != 0;  /* OSXSAVE */
        int avx_hw = (ecx & (1u << 28)) != 0;
        if (osxsave && avx_hw) {
            unsigned xlo, xhi;
            __asm__ __volatile__("xgetbv" : "=a"(xlo), "=d"(xhi) : "c"(0));
            /* XCR0 位 1=SSE、位 2=AVX 必须同时启用 */
            if ((xlo & 0x6u) == 0x6u) f |= 1u; /* OS 已启用 AVX 状态 */
            /* 位 5=opmask、位 6=ZMM_Hi256、位 7=Hi16_ZMM：AVX-512 状态 */
            if ((xlo & 0xe0u) == 0xe0u) f |= 64u; /* OS 已启用 AVX-512 状态 */
        }
    }
    if (maxleaf >= 7) {
        __cpuid_count(7, 0, eax, ebx, ecx, edx);
        if (f & 1u) { /* 仅在 OS 支持 AVX 时才认 AVX2 */
            if (ebx & (1u << 5)) f |= 2u;  /* AVX2 */
        }
        if ((f & 64u) && (ebx & (1u << 16))) f |= 4u;  /* AVX512F */
        if (ebx & (1u << 30)) f |= 8u;  /* AVX512BW */
        if (ebx & (1u << 17)) f |= 16u; /* AVX512DQ */
        if (ebx & (1u << 31)) f |= 32u; /* AVX512VL */
    }
    cached = f;
    return f;
}
#endif /* x86 */

/* ------------------------------------------------------------------ */
/* 常驻线程池：双屏障派发，O(线程数) 内存                              */
/* ------------------------------------------------------------------ */
typedef struct {
    const int *a;
    size_t lo, hi;
    long result;
} am_job_t;

static am_job_t *g_jobs;
static int g_njobs;
static pthread_t *g_threads;
static int g_pool_size;
static pthread_barrier_t g_bar_start, g_bar_done;
static pthread_once_t g_pool_once = PTHREAD_ONCE_INIT;

static void *pool_worker(void *arg) {
    int id = (int)(intptr_t)arg;
    for (;;) {
        pthread_barrier_wait(&g_bar_start);
        if (id < g_njobs) {
            am_job_t *j = &g_jobs[id];
#if defined(__x86_64__) || defined(__i386__)
            unsigned f = cpu_features();
            if ((f & 0x3eu) == 0x3eu)
                j->result = (long)argmin_avx512_chunk(j->a + j->lo, j->hi - j->lo) + (long)j->lo;
            else if (f & 2u)
                j->result = (long)argmin_avx2_chunk(j->a + j->lo, j->hi - j->lo) + (long)j->lo;
            else
                j->result = argmin_scalar(j->a + j->lo, j->hi - j->lo) + (long)j->lo;
#else
            j->result = argmin_scalar(j->a + j->lo, j->hi - j->lo) + (long)j->lo;
#endif
        }
        pthread_barrier_wait(&g_bar_done);
    }
    return NULL;
}

static void pool_init(void) {
    long ncpu = sysconf(_SC_NPROCESSORS_ONLN);
    if (ncpu < 1) ncpu = 1;
    if (ncpu > 12) ncpu = 12;
    g_pool_size = (int)ncpu;
    g_jobs = (am_job_t *)calloc((size_t)g_pool_size, sizeof(am_job_t));
    g_threads = (pthread_t *)calloc((size_t)g_pool_size, sizeof(pthread_t));
    pthread_barrier_init(&g_bar_start, NULL, (unsigned)g_pool_size + 1u);
    pthread_barrier_init(&g_bar_done, NULL, (unsigned)g_pool_size + 1u);
    pthread_attr_t attr;
    pthread_attr_init(&attr);
    /* worker 只用很小的栈，显式收窄，降低建池开销与占用 */
    pthread_attr_setstacksize(&attr, 512 * 1024);
    for (int t = 0; t < g_pool_size; t++)
        pthread_create(&g_threads[t], &attr, pool_worker, (void *)(intptr_t)t);
    pthread_attr_destroy(&attr);
}

/* 小于该规模直接单线程，避免屏障/调度开销 */
#define AM_MT_THRESHOLD 1000000u

int p1_argmin(const int *a, size_t n) {
    if (n == 0) return -1;
#if defined(__x86_64__) || defined(__i386__)
    unsigned f = cpu_features();
    int have512 = ((f & 0x3eu) == 0x3eu);
    int have2 = (f & 2u) != 0;
#endif
    if (n < AM_MT_THRESHOLD) {
#if defined(__x86_64__) || defined(__i386__)
        if (have512) return (int)argmin_avx512_chunk(a, n);
        if (have2) return (int)argmin_avx2_chunk(a, n);
#endif
        return (int)argmin_scalar(a, n);
    }

    pthread_once(&g_pool_once, pool_init);
    int T = g_pool_size;
    /* 每线程至少 64K 元素，避免小块过多 */
    while (T > 1 && (n / (size_t)T) < 65536u) T--;
    g_njobs = T;
    for (int t = 0; t < T; t++) {
        g_jobs[t].a = a;
        g_jobs[t].lo = (size_t)t * n / (size_t)T;
        g_jobs[t].hi = (size_t)(t + 1) * n / (size_t)T;
    }
    pthread_barrier_wait(&g_bar_start);
    pthread_barrier_wait(&g_bar_done);

    long bi = g_jobs[0].result;
    int bv = a[bi];
    for (int t = 1; t < T; t++) {
        long idx = g_jobs[t].result;
        int v = a[idx];
        if (v < bv || (v == bv && idx < bi)) { bv = v; bi = idx; }
    }
    return (int)bi;
}
