#define _POSIX_C_SOURCE 200809L
#include "kth.h"

#include <time.h>

/*
 * 第 K 小选择：两条零堆分配路径。
 *
 * 1) 有界堆扫描（k 落在两端小秩窗口时，服务端默认 k=10 走这里）：
 *    只维护至多 KTH_HEAP_CAP 个元素的栈上堆，单趟顺序扫描，O(n log m)，
 *    m <= 64，实际接近线性；不修改输入。
 *
 * 2) MSB 基数窄化（中间秩，如中位数）：按 int32 的 4 个字节从高位到低位
 *    统计 256 桶、定位包含秩 k 的桶、把该桶原地收拢到活动区间前端，
 *    然后只在该桶上继续下一字节。严格 O(4n) 最坏情况，无比较器病态，
 *    重复值与 INT_MIN/INT_MAX 边界天然正确；只在栈上放 256 项计数表。
 */

static uint64_t p2_now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static inline uint32_t p2_key32(int x) {
    /* 翻符号位：有符号 int 的数值序 == 变换后 uint32 的字典序 */
    return (uint32_t)x ^ 0x80000000u;
}

static inline void p2_swap(int *a, size_t i, size_t j) {
    int t = a[i];
    a[i] = a[j];
    a[j] = t;
}

/* ---------------- 路径 1：栈上有界堆 ---------------- */

/* 最大堆下沉：h[0] 是堆内最大值 */
static void p2_max_sift_down(int *h, size_t m, size_t i) {
    for (;;) {
        size_t l = 2 * i + 1, r = l + 1, best = i;
        if (l < m && h[l] > h[best]) best = l;
        if (r < m && h[r] > h[best]) best = r;
        if (best == i) return;
        p2_swap(h, i, best);
        i = best;
    }
}

/* 最小堆下沉：h[0] 是堆内最小值 */
static void p2_min_sift_down(int *h, size_t m, size_t i) {
    for (;;) {
        size_t l = 2 * i + 1, r = l + 1, best = i;
        if (l < m && h[l] < h[best]) best = l;
        if (r < m && h[r] < h[best]) best = r;
        if (best == i) return;
        p2_swap(h, i, best);
        i = best;
    }
}

/* k 位于低端：保留最小的 k+1 个，堆顶即第 k 小（0-based）。m = k+1 <= CAP。 */
static int p2_heap_smallest(const int *a, size_t n, size_t k) {
    int h[KTH_HEAP_CAP];
    size_t m = k + 1;
    for (size_t i = 0; i < m; i++) h[i] = a[i];
    for (size_t i = m / 2; i-- > 0;) p2_max_sift_down(h, m, i);
    for (size_t i = m; i < n; i++) {
        if (a[i] < h[0]) {
            h[0] = a[i];
            p2_max_sift_down(h, m, 0);
        }
    }
    return h[0];
}

/* k 位于高端：保留最大的 n-k 个，堆顶（其中最小者）即第 k 小。m = n-k <= CAP。 */
static int p2_heap_largest(const int *a, size_t n, size_t k) {
    int h[KTH_HEAP_CAP];
    size_t m = n - k;
    for (size_t i = 0; i < m; i++) h[i] = a[i];
    for (size_t i = m / 2; i-- > 0;) p2_min_sift_down(h, m, i);
    for (size_t i = m; i < n; i++) {
        if (a[i] > h[0]) {
            h[0] = a[i];
            p2_min_sift_down(h, m, 0);
        }
    }
    return h[0];
}

/* ---------------- 路径 2：MSB 基数窄化（就地） ---------------- */

static int p2_radix_select(int *a, size_t n, size_t k) {
    size_t lo = 0, hi = n;   /* 活动区间 [lo, hi) */
    size_t rank = k;         /* rank 是活动区间内的 0-based 秩 */

    for (int byte = 3; byte >= 0; byte--) {
        unsigned shift = (unsigned)byte * 8u;
        size_t cnt[256];
        for (int b = 0; b < 256; b++) cnt[b] = 0;

        for (size_t i = lo; i < hi; i++)
            cnt[(p2_key32(a[i]) >> shift) & 0xFFu]++;

        /* 定位 rank 落在哪个字节桶 */
        size_t acc = 0, bucket = 0;
        for (size_t b = 0; b < 256; b++) {
            if (rank < acc + cnt[b]) { bucket = b; break; }
            acc += cnt[b];
        }
        size_t local_rank = rank - acc;

        /* 该字节在活动区间内是否只有一个桶：是则无需收拢，直接进下一字节 */
        int nonempty = 0;
        for (size_t b = 0; b < 256; b++) if (cnt[b]) nonempty++;
        if (nonempty == 1) {
            rank = local_rank;
            continue;
        }

        /* 把目标桶的元素原地收拢到活动区间前端 [lo, p) */
        size_t p = lo;
        unsigned bb = (unsigned)bucket;
        for (size_t i = lo; i < hi; i++) {
            if (((p2_key32(a[i]) >> shift) & 0xFFu) == bb) {
                p2_swap(a, p, i);
                p++;
            }
        }
        hi = p;
        rank = local_rank;
    }

    /* 四个字节都定下来后，活动区间内所有键相同，即所有值相同 */
    return a[lo + rank];
}

/* ---------------- 公共入口 ---------------- */

int p2_kth_select(int *a, size_t n, size_t k) {
    if (a == NULL || n == 0 || k >= n) return 0;
    if (k + 1 <= KTH_HEAP_CAP) return p2_heap_smallest(a, n, k);
    if (n - k <= KTH_HEAP_CAP) return p2_heap_largest(a, n, k);
    return p2_radix_select(a, n, k);
}

int p2_kth_select_mut(int *a, size_t n, size_t k) {
    return p2_kth_select(a, n, k);
}

const char *p2_kth_algo_name(void) {
    return "stack-heap-stream(k<=64 window) + msb-radix-narrow";
}

unsigned p2_kth_heap_cap(void) {
    return (unsigned)KTH_HEAP_CAP;
}

/* ---------------- 整批入口（两次封送的原生侧） ---------------- */

int p2_kth_batch(int *data, size_t total,
                 const size_t *off, const size_t *len, const size_t *ks,
                 size_t B, int *out, uint64_t *ns_each) {
    if (data == NULL || off == NULL || len == NULL || ks == NULL || out == NULL)
        return -1;
    if (B == 0) return -2;

    for (size_t i = 0; i < B; i++) {
        if (len[i] == 0 || ks[i] >= len[i]) return -4;
        if (off[i] > total || len[i] > total - off[i]) return -3;
    }

    for (size_t i = 0; i < B; i++) {
        uint64_t t0 = ns_each ? p2_now_ns() : 0;
        out[i] = p2_kth_select(data + off[i], len[i], ks[i]);
        if (ns_each) ns_each[i] = p2_now_ns() - t0;
    }
    return 0;
}
