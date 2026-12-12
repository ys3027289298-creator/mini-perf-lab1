/*
 * 稳定去重：保留每个值第一次出现的位置，输出是输入的子序列。
 *
 * 算法（单线程、两遍、无哈希表）：
 *   1. 按值的最高 8 位做一次**稳定**的桶划分（计数 + 前缀和 + 顺序散列）。
 *      桶内顺序 = 输入顺序，桶之间按高位有序，所以“第一次出现”的位置信息
 *      在划分后完整保留。
 *   2. 逐桶扫描。同一个桶里的元素高 8 位相同，是否重复只看剩下的 24 位；
 *      用一张 2^24 位的位图（2 MiB）逐桶判重。一个桶处理完，把它置过的
 *      位按 touch 列表清回 0，位图便始终干净，无需整表清零。
 *
 * 为什么是这套结构：
 *   - 位图键是 24 位，而同一个桶里所有值的高 8 位相同，所以 24 位足以精确
 *     区分桶内任意两个不同的值——不需要哈希、没有探测链、没有误判；
 *   - 命中与否与数据分布无关：随机值、大量重复、全部相同、完全无重复，
 *     走的是同一段代码，只有 touch 表的长度不同；
 *   - 全流程只有 O(n) 次顺序读写 + 每元素一次位访问，附加内存随 n 线性。
 *
 * 工作缓冲：一次约 78 MB（n=600 万时）。若每次调用都 malloc/free，
 * 缓冲区会回到系统，下一次调用重新触发缺页（实测慢一倍）。这里保留一块
 * 只增不减的工作缓冲跨调用复用，使稳态耗时稳定在“算”本身；缓冲不保存
 * 任何与某次输入相关的状态，每次调用都会按 n 重新初始化用到的部分，
 * 所以对正确性没有影响。多线程同时调用时（首调用/扩容存在竞争）不是
 * 线程安全的；服务端并发场景请每个线程用独立的 p1_dedup_stable_alloc/
 * free 组合，或在入口加锁。
 *
 * 复杂度：O(n) 时间；额外内存 = n 条记录 + n 字节 keep + n 个 touch 项
 * （均为 O(n)）+ 固定 2 MiB 位图。
 */
#include "dedup_fast.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    uint32_t k;  /* 值的位模式（只做相等比较，用无符号存不影响结果） */
    uint32_t v;  /* 原下标 */
} dedup_rec;

#define DEDUP_BUCKETS 256u
#define DEDUP_BITS    (1u << 24)           /* 桶内 24 位候选域 */
#define DEDUP_WORDS   (DEDUP_BITS / 64u)   /* 262144 字 = 2 MiB */
#define DEDUP_SMALL   64u                  /* 极小输入直接 O(n^2) */

/* 跨调用复用的工作缓冲。n 只增不减地扩容；与输入相关的内容每次重写。 */
typedef struct {
    dedup_rec *rec;
    uint32_t *touch;
    unsigned char *keep;
    uint64_t *bits;
    uint32_t *h4;
    uint32_t *ends;
    size_t rec_cap;   /* rec/keep/touch 的容量（按 n） */
    int ready;
} dedup_ws;

static dedup_ws g_ws;

static size_t dedup_naive(const int *a, size_t n, int *out) {
    size_t m = 0;
    for (size_t i = 0; i < n; i++) {
        size_t j = 0;
        for (; j < m; j++) if (out[j] == a[i]) break;
        if (j == m) out[m++] = a[i];
    }
    return m;
}

/* 确保工作缓冲能放下 n 个元素；失败返回 0。 */
static int dedup_ws_reserve(dedup_ws *w, size_t n) {
    if (w->ready && w->rec_cap >= n) return 1;
    if (w->rec_cap < n) {
        dedup_rec *rec = (dedup_rec *)malloc(n * sizeof(dedup_rec));
        uint32_t *touch = (uint32_t *)malloc((n + 64) * sizeof(uint32_t));
        unsigned char *keep = (unsigned char *)malloc(n);
        if (!rec || !touch || !keep) { free(rec); free(touch); free(keep); return 0; }
        free(w->rec); free(w->touch); free(w->keep);
        w->rec = rec; w->touch = touch; w->keep = keep; w->rec_cap = n;
    }
    if (!w->bits) w->bits = (uint64_t *)calloc(DEDUP_WORDS, sizeof(uint64_t));
    if (!w->h4) w->h4 = (uint32_t *)malloc(4 * DEDUP_BUCKETS * sizeof(uint32_t));
    if (!w->ends) w->ends = (uint32_t *)malloc(DEDUP_BUCKETS * sizeof(uint32_t));
    if (!w->bits || !w->h4 || !w->ends) return 0;
    w->ready = 1;
    return 1;
}

size_t p1_dedup_stable_fast(const int *a, size_t n, int *out) {
    if (n == 0) return 0;
    if (n < DEDUP_SMALL) return dedup_naive(a, n, out);

    dedup_ws *w = &g_ws;
    if (!dedup_ws_reserve(w, n)) return dedup_naive(a, n, out);

    dedup_rec *rec = w->rec;
    uint32_t *touch = w->touch;
    unsigned char *keep = w->keep;
    uint64_t *bits = w->bits;
    uint32_t *ends = w->ends;

    /* ---- 第 1 遍：四路交错计数，打断计数器的进位依赖 ---- */
    uint32_t *c0 = w->h4, *c1 = w->h4 + DEDUP_BUCKETS,
             *c2 = w->h4 + 2 * DEDUP_BUCKETS, *c3 = w->h4 + 3 * DEDUP_BUCKETS;
    memset(w->h4, 0, 4 * DEDUP_BUCKETS * sizeof(uint32_t));
    size_t i = 0;
    for (; i + 4 <= n; i += 4) {
        c0[(uint32_t)a[i]     >> 24]++;
        c1[(uint32_t)a[i + 1] >> 24]++;
        c2[(uint32_t)a[i + 2] >> 24]++;
        c3[(uint32_t)a[i + 3] >> 24]++;
    }
    for (; i < n; i++) c0[(uint32_t)a[i] >> 24]++;

    /* ---- 前缀和：c0[d] 成为桶 d 的运行写指针，ends[d] 为桶 d 末尾 ---- */
    uint32_t s = 0;
    for (uint32_t d = 0; d < DEDUP_BUCKETS; d++) {
        uint32_t c = c0[d] + c1[d] + c2[d] + c3[d];
        c0[d] = s;
        s += c;
        ends[d] = s;
    }

    /* ---- 稳定散列：同一桶里按输入顺序落位 ---- */
    for (size_t x = 0; x < n; x++) {
        uint32_t k = (uint32_t)a[x];
        uint32_t b = k >> 24;
        rec[c0[b]].k = k;
        rec[c0[b]].v = (uint32_t)x;
        c0[b]++;
    }

    /* ---- 第 2 遍：逐桶用 24 位位图判重 ---- */
    memset(keep, 0, n);
    size_t bstart = 0;
    for (uint32_t b = 0; b < DEDUP_BUCKETS; b++) {
        size_t bend = ends[b];
        if (bend > bstart) {
            size_t nt = 0;
            for (size_t x = bstart; x < bend; x++) {
                uint32_t low = rec[x].k & (DEDUP_BITS - 1);
                uint64_t *wd = &bits[low >> 6];
                uint64_t msk = (uint64_t)1 << (low & 63);
                if (!(*wd & msk)) {          /* 桶内第一次出现，保留 */
                    *wd |= msk;
                    keep[rec[x].v] = 1;
                    touch[nt++] = low;
                }
            }
            /* 只清本桶置过的位，位图跨桶保持干净 */
            for (size_t t = 0; t < nt; t++) {
                uint32_t low = touch[t];
                bits[low >> 6] &= ~((uint64_t)1 << (low & 63));
            }
        }
        bstart = bend;
    }

    /* ---- 按原顺序收集 ---- */
    size_t m = 0;
    for (size_t x = 0; x < n; x++) {
        out[m] = a[x];
        m += keep[x];
    }
    return m;
}

void p1_dedup_stable_release(void) {
    dedup_ws *w = &g_ws;
    free(w->rec); free(w->touch); free(w->keep); free(w->bits); free(w->h4); free(w->ends);
    memset(w, 0, sizeof *w);
}
