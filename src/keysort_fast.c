/*
 * 按键排序记录的快内核：打包 (key, val) 为 64 位整条搬动，
 * 自适应两级稳定基数排序 + 分阶段并行。设计与契约见 keysort_fast.h。
 */
#include "keysort_fast.h"

#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#ifdef __linux__
#include <sys/mman.h>
#endif

#ifdef __GNUC__
#define KS_PREFETCH(addr) __builtin_prefetch((addr), 1, 1)
#else
#define KS_PREFETCH(addr) ((void)0)
#endif

#define KS_PART_BITS    11   /* 第一级分桶位数：2048 个桶 */
#define KS_DIGIT_BITS   11   /* 桶内每趟基数位数 */
#define KS_BUCKETS      (1u << KS_PART_BITS)
#define KS_DIGITS       (1u << KS_DIGIT_BITS)
#define KS_MIN_PARALLEL 262144u
#define KS_MAX_THREADS  16
#define KS_DEFAULT_CAP  8    /* 自动线程数=物理核数；共享机上比超线程更稳 */
#define KS_INSERTION    40u  /* 桶内 / 小规模直接插入 */

static int g_threads_override = 0; /* 0 = 自动 */

/* 进程内复用的主临时缓冲（n 条打包记录），避免每次调用重新 mmap
 * 168 MB 并重新缺页。只在单进程串行调用契约下使用（本库所有入口
 * 都是同步的；内部工作线程不回调本文件的入口）。 */
static uint64_t *g_pack_tmp;
static size_t g_pack_cap; /* 单位：uint64_t 条数 */

static uint64_t *pack_tmp_acquire(size_t n) {
    if (g_pack_cap < n) {
        uint64_t *p = (uint64_t *)malloc(n * sizeof(uint64_t));
        if (!p) return NULL;
        free(g_pack_tmp);
        g_pack_tmp = p;
        g_pack_cap = n;
#ifdef MADV_HUGEPAGE
        /* 168MB 随机分散写：提示透明大页，降低 TLB 缺失。仅提示。 */
        madvise(p, n * sizeof(uint64_t), MADV_HUGEPAGE);
#endif
    }
    return g_pack_tmp;
}

__attribute__((destructor)) static void pack_tmp_release(void) {
    free(g_pack_tmp);
    g_pack_tmp = NULL;
    g_pack_cap = 0;
}

/* 有符号 int 序 -> 无符号 32 位序：翻转符号位。 */
static inline uint32_t key_bits(int k) { return (uint32_t)k ^ 0x80000000u; }
static inline uint64_t pack_rec(int k, int v) {
    return ((uint64_t)key_bits(k) << 32) | (uint32_t)v;
}

/* 两条数组一起的稳定插入排序，严格 > 才移动 => 相等键保持原序。 */
static void insertion_pairs(int *keys, int *vals, size_t n) {
    for (size_t i = 1; i < n; i++) {
        int k = keys[i], v = vals[i];
        size_t j = i;
        while (j > 0 && keys[j - 1] > k) {
            keys[j] = keys[j - 1];
            vals[j] = vals[j - 1];
            j--;
        }
        keys[j] = k;
        vals[j] = v;
    }
}

/* 打包记录的稳定插入排序：只比较高 32 位 key，整条 64 位一起搬。 */
static void insertion_packed(uint64_t *a, size_t n) {
    for (size_t i = 1; i < n; i++) {
        uint64_t v = a[i];
        uint32_t kv = (uint32_t)(v >> 32);
        size_t j = i;
        while (j > 0 && (uint32_t)(a[j - 1] >> 32) > kv) {
            a[j] = a[j - 1];
            j--;
        }
        a[j] = v;
    }
}

/* 一趟稳定计数排序：src 的打包记录按 key 第 shift 位起 bits 位排序到 dst。 */
static void count_pass(const uint64_t *src, uint64_t *dst, size_t n,
                       int shift, int bits, uint32_t *cnt) {
    uint32_t nb = 1u << bits;
    uint32_t mask = nb - 1u;
    memset(cnt, 0, sizeof(uint32_t) * nb);
    for (size_t i = 0; i < n; i++)
        cnt[((uint32_t)(src[i] >> 32) >> shift) & mask]++;
    uint32_t sum = 0;
    for (uint32_t d = 0; d < nb; d++) {
        uint32_t c = cnt[d];
        cnt[d] = sum; /* 起始落点 */
        sum += c;
    }
    for (size_t i = 0; i < n; i++) {
        uint32_t d = ((uint32_t)(src[i] >> 32) >> shift) & mask;
        dst[cnt[d]++] = src[i];
    }
}

/* 最后一趟：计数排序并直接把打包记录拆回 keys/vals。 */
static void count_pass_split(const uint64_t *src, int *out_k, int *out_v,
                             size_t n, int shift, int bits, uint32_t *cnt) {
    uint32_t nb = 1u << bits;
    uint32_t mask = nb - 1u;
    memset(cnt, 0, sizeof(uint32_t) * nb);
    for (size_t i = 0; i < n; i++)
        cnt[((uint32_t)(src[i] >> 32) >> shift) & mask]++;
    uint32_t sum = 0;
    for (uint32_t d = 0; d < nb; d++) {
        uint32_t c = cnt[d];
        cnt[d] = sum;
        sum += c;
    }
    for (size_t i = 0; i < n; i++) {
        uint64_t rec = src[i];
        uint32_t d = ((uint32_t)(rec >> 32) >> shift) & mask;
        size_t p = (size_t)cnt[d]++;
        out_k[p] = (int)((uint32_t)(rec >> 32) ^ 0x80000000u);
        out_v[p] = (int)(uint32_t)rec;
    }
}

/*
 * 桶内排序。src 指向桶内打包记录（高位 key 的分桶窗口已全部相同），
 * rem_bits 是窗口之下还需排序的位数。结果写到 out_k/out_v（长度 n）。
 * loc 是至少 n 条的打包 scratch，cnt 至少 KS_DIGITS 个 uint32。
 */
static void bucket_sort(const uint64_t *src, size_t n,
                        uint64_t *loc, uint32_t *cnt,
                        int *out_k, int *out_v,
                        int rem_bits, int lo_bits) {
    if (n == 0) return;
    if (n <= KS_INSERTION || rem_bits <= 0) {
        memcpy(loc, src, n * sizeof(uint64_t));
        if (n > 1 && n <= KS_INSERTION) insertion_packed(loc, n);
        for (size_t i = 0; i < n; i++) {
            out_k[i] = (int)((uint32_t)(loc[i] >> 32) ^ 0x80000000u);
            out_v[i] = (int)(uint32_t)loc[i];
        }
        return;
    }
    int hi_bits = rem_bits - lo_bits;
    if (hi_bits <= 0) {
        /* 低位一趟即可，直接拆回。 */
        count_pass_split(src, out_k, out_v, n, 0, rem_bits, cnt);
        return;
    }
    /* LSD：先排低 lo_bits（src -> loc），再排高 hi_bits（loc -> 拆回）。 */
    count_pass(src, loc, n, 0, lo_bits, cnt);
    count_pass_split(loc, out_k, out_v, n, lo_bits, hi_bits, cnt);
}

typedef struct ks_ctx {
    int *keys;
    int *vals;
    size_t n;
    int nth;

    uint64_t *tmp;        /* n 条打包记录 */
    size_t *blo;         /* KS_BUCKETS+1 桶边界 */
    uint32_t *hist;      /* nth * KS_BUCKETS */
    size_t *cursor;      /* nth * KS_BUCKETS 线程内桶写游标 */
    size_t *chunk;       /* nth+1 段边界 */
    uint32_t *chunk_and;  /* 各段按位与 */
    uint32_t *chunk_or;  /* 各段按位或 */
    int *chunk_asc;      /* 各段内部是否已升序 */

    int part_shift;      /* 分桶窗口位移 */
    int rem_bits;        /* 窗口之下待排位数 */
    int lo_bits;         /* 桶内第一趟位数 */
    int hist_valid;      /* 阶段 1 的高 11 位直方图是否就是最终窗口 */
    size_t bmax;         /* 最大桶记录数 */

    uint64_t **bloc;     /* nth 个桶内 scratch */
    uint32_t **bcnt;     /* nth 个计数数组 */
    atomic_int next_bucket;
} ks_ctx;

typedef void (*ks_stage_fn)(ks_ctx *c, int tid);

typedef struct {
    ks_ctx *c;
    int tid;
    ks_stage_fn fn;
} ks_job;

static void *ks_trampoline(void *arg) {
    ks_job *j = (ks_job *)arg;
    j->fn(j->c, j->tid);
    return NULL;
}

/* 跑一个按段/按桶并行的阶段；nth==1 时直接在当前线程执行。
 * 线程创建失败时 join 已起线程，并在主线程补跑剩余 tid，
 * 保证每个分段恰好处理一次（桶阶段靠原子领桶，重复进入也安全）。 */
static void run_stage(ks_ctx *c, ks_stage_fn fn) {
    if (c->nth <= 1) {
        fn(c, 0);
        return;
    }
    pthread_t *th = (pthread_t *)malloc((size_t)c->nth * sizeof(pthread_t));
    ks_job *jobs = (ks_job *)malloc((size_t)c->nth * sizeof(ks_job));
    if (!th || !jobs) {
        free(th);
        free(jobs);
        for (int t = 0; t < c->nth; t++) fn(c, t);
        return;
    }
    int started = 0;
    for (int t = 0; t < c->nth; t++) {
        jobs[t].c = c;
        jobs[t].tid = t;
        jobs[t].fn = fn;
        if (pthread_create(&th[t], NULL, ks_trampoline, &jobs[t]) != 0) break;
        started++;
    }
    for (int t = 0; t < started; t++) pthread_join(th[t], NULL);
    for (int t = started; t < c->nth; t++) fn(c, t);
    free(th);
    free(jobs);
}

/* 阶段 1：段内公共位 / 升序 / 固定高 11 位直方图。 */
static void stage_profile(ks_ctx *c, int t) {
    size_t lo = c->chunk[t], hi = c->chunk[t + 1];
    uint32_t andv = 0xffffffffu, orv = 0;
    int asc = 1;
    uint32_t prev = 0;
    uint32_t *h = c->hist + (size_t)t * KS_BUCKETS;
    memset(h, 0, KS_BUCKETS * sizeof(uint32_t));
    const uint32_t top_shift = 32 - KS_PART_BITS;
    const uint32_t mask = KS_BUCKETS - 1u;
    for (size_t i = lo; i < hi; i++) {
        uint32_t b = key_bits(c->keys[i]);
        andv &= b;
        orv |= b;
        if (i > lo && asc && prev > b) asc = 0;
        prev = b;
        h[(b >> top_shift) & mask]++;
    }
    if (lo == hi) {
        andv = 0xffffffffu;
        orv = 0;
    }
    c->chunk_and[t] = andv;
    c->chunk_or[t] = orv;
    c->chunk_asc[t] = asc;
}

/* 阶段 1b：最终窗口与高 11 位不一致时，按选定窗口重算直方图。 */
static void stage_rehist(ks_ctx *c, int t) {
    size_t lo = c->chunk[t], hi = c->chunk[t + 1];
    uint32_t *h = c->hist + (size_t)t * KS_BUCKETS;
    memset(h, 0, KS_BUCKETS * sizeof(uint32_t));
    uint32_t shift = (uint32_t)c->part_shift;
    uint32_t mask = KS_BUCKETS - 1u;
    for (size_t i = lo; i < hi; i++)
        h[(key_bits(c->keys[i]) >> shift) & mask]++;
}

/* 阶段 2：稳定分散。各线程只写自己在每个桶里的预留区间。 */
static void stage_scatter(ks_ctx *c, int t) {
    size_t lo = c->chunk[t], hi = c->chunk[t + 1];
    size_t *cur = c->cursor + (size_t)t * KS_BUCKETS;
    uint32_t shift = (uint32_t)c->part_shift;
    uint32_t mask = KS_BUCKETS - 1u;
    for (size_t i = lo; i < hi; i++) {
        uint32_t b = key_bits(c->keys[i]);
        uint32_t d = (b >> shift) & mask;
        size_t p = cur[d]++;
        KS_PREFETCH(&c->tmp[p]);
        /* 直接复用已算好的翻转位 key，避免再次读 keys[i] / 异或。 */
        c->tmp[p] = ((uint64_t)b << 32) | (uint32_t)c->vals[i];
    }
}

/* 阶段 3：原子领桶，桶内排序并拆回 keys/vals。 */
static void stage_buckets(ks_ctx *c, int t) {
    uint64_t *loc = c->bloc[t];
    uint32_t *cnt = c->bcnt[t];
    for (;;) {
        int b = atomic_fetch_add_explicit(&c->next_bucket, 1, memory_order_relaxed);
        if (b >= (int)KS_BUCKETS) break;
        size_t start = c->blo[b];
        size_t bn = c->blo[b + 1] - start;
        if (bn == 0) continue;
        bucket_sort(c->tmp + start, bn, loc, cnt,
                    c->keys + start, c->vals + start,
                    c->rem_bits, c->lo_bits);
    }
}

/* 选择分桶窗口：以最高变化位 h 为顶，向下取最多 11 位作为桶号。
 * 这样重复键集中在小值域时，分桶窗口仍覆盖真正变化的高位，
 * 桶均保持很小；返回的 rem_bits 是窗口以下还要基数排的位数。 */
static void choose_layout(uint32_t varies, int *part_shift, int *rem_bits,
                          int *lo_bits, int *hist_valid) {
    int h = 31;
    while (h >= 0 && !(varies & (1u << h))) h--;
    if (h < 0) {
        *part_shift = 0;
        *rem_bits = 0;
        *lo_bits = 0;
        *hist_valid = 1;
        return;
    }
    int vary_bits = h + 1;
    int pb = vary_bits < KS_PART_BITS ? vary_bits : KS_PART_BITS;
    int shift = h + 1 - pb;
    *part_shift = shift;
    *rem_bits = shift;
    *lo_bits = shift < KS_DIGIT_BITS ? shift : KS_DIGIT_BITS;
    /* 阶段 1 算的是固定高 11 位（位移 21），只有窗口恰好是它时可复用。 */
    *hist_valid = (pb == KS_PART_BITS && shift == 32 - KS_PART_BITS);
}

int ks_threads(void) {
    if (g_threads_override > 0) return g_threads_override;
    long ncpu = sysconf(_SC_NPROCESSORS_ONLN);
    if (ncpu < 1) ncpu = 1;
    int t = (int)ncpu;
    if (t > KS_DEFAULT_CAP) t = KS_DEFAULT_CAP;
    return t;
}

int ks_set_threads(int threads) {
    if (threads < 0) return -1;
    if (threads > KS_MAX_THREADS) threads = KS_MAX_THREADS;
    g_threads_override = threads;
    return 0;
}

const char *ks_kernel_name(void) { return "packed-adaptive-two-level-radix"; }

/* 桶阶段 scratch 分配失败时的单线程兜底：逐桶排序。
 * 先尝试正常的缓存式桶排序；连 scratch 都没有时退化为桶内原地插入，
 * 再拆回——慢，但契约仍然成立。 */
static void buckets_serial_fallback(ks_ctx *c) {
    uint64_t *loc = (uint64_t *)malloc(c->bmax * sizeof(uint64_t));
    uint32_t *cnt = (uint32_t *)malloc(KS_DIGITS * sizeof(uint32_t));
    if (loc && cnt) {
        for (unsigned b = 0; b < KS_BUCKETS; b++) {
            size_t start = c->blo[b];
            size_t bn = c->blo[b + 1] - start;
            bucket_sort(c->tmp + start, bn, loc, cnt,
                        c->keys + start, c->vals + start,
                        c->rem_bits, c->lo_bits);
        }
        free(loc);
        free(cnt);
        return;
    }
    free(loc);
    free(cnt);
    for (unsigned b = 0; b < KS_BUCKETS; b++) {
        size_t start = c->blo[b];
        size_t bn = c->blo[b + 1] - start;
        if (bn == 0) continue;
        insertion_packed(c->tmp + start, bn);
        for (size_t i = 0; i < bn; i++) {
            uint64_t rec = c->tmp[start + i];
            c->keys[start + i] = (int)((uint32_t)(rec >> 32) ^ 0x80000000u);
            c->vals[start + i] = (int)(uint32_t)rec;
        }
    }
}

void ks_sort_by_key(int *keys, int *vals, size_t n) {
    if (keys == NULL || vals == NULL || n < 2) return;
    if (n <= KS_INSERTION) {
        insertion_pairs(keys, vals, n);
        return;
    }

    int nth = ks_threads();
    if (n < KS_MIN_PARALLEL) {
        nth = 1;
    } else {
        size_t want = (n + KS_MIN_PARALLEL - 1) / KS_MIN_PARALLEL;
        if ((size_t)nth > want) nth = (int)want;
        if (nth < 1) nth = 1;
    }

    uint64_t *tmp = pack_tmp_acquire(n);
    size_t *blo = (size_t *)malloc((KS_BUCKETS + 1) * sizeof(size_t));
    uint32_t *hist = (uint32_t *)malloc((size_t)nth * KS_BUCKETS * sizeof(uint32_t));
    size_t *cursor = (size_t *)malloc((size_t)nth * KS_BUCKETS * sizeof(size_t));
    size_t *chunk = (size_t *)malloc((size_t)(nth + 1) * sizeof(size_t));
    uint32_t *chunk_and = (uint32_t *)malloc((size_t)nth * sizeof(uint32_t));
    uint32_t *chunk_or = (uint32_t *)malloc((size_t)nth * sizeof(uint32_t));
    int *chunk_asc = (int *)malloc((size_t)nth * sizeof(int));
    uint64_t **bloc = (uint64_t **)calloc((size_t)nth, sizeof(uint64_t *));
    uint32_t **bcnt = (uint32_t **)calloc((size_t)nth, sizeof(uint32_t *));

    if (!tmp || !blo || !hist || !cursor || !chunk ||
        !chunk_and || !chunk_or || !chunk_asc || !bloc || !bcnt) {
        free(blo); free(hist); free(cursor); free(chunk);
        free(chunk_and); free(chunk_or); free(chunk_asc);
        free(bloc); free(bcnt);
        insertion_pairs(keys, vals, n);
        return;
    }

    ks_ctx c;
    memset(&c, 0, sizeof(c));
    c.keys = keys;
    c.vals = vals;
    c.n = n;
    c.nth = nth;
    c.tmp = tmp;
    c.blo = blo;
    c.hist = hist;
    c.cursor = cursor;
    c.chunk = chunk;
    c.chunk_and = chunk_and;
    c.chunk_or = chunk_or;
    c.chunk_asc = chunk_asc;
    c.bloc = bloc;
    c.bcnt = bcnt;
    atomic_init(&c.next_bucket, 0);

    for (int t = 0; t <= nth; t++)
        chunk[t] = (size_t)((unsigned long long)n * (unsigned long long)t /
                            (unsigned long long)nth);

    /* 阶段 1：直方图 + 公共位 + 升序。 */
    run_stage(&c, stage_profile);

    uint32_t andv = 0xffffffffu, orv = 0;
    int asc = 1;
    for (int t = 0; t < nth; t++) {
        andv &= chunk_and[t];
        orv |= chunk_or[t];
        if (!chunk_asc[t]) asc = 0;
    }
    for (int t = 1; t < nth; t++) {
        size_t b = chunk[t];
        if (b > 0 && b < n && key_bits(keys[b - 1]) > key_bits(keys[b]))
            asc = 0;
    }
    uint32_t varies = orv ^ andv;

    /* C3 全等：输入顺序就是要求的稳定顺序；已升序同理，原样返回。 */
    if (varies == 0 || asc) {
        free(blo); free(hist); free(cursor); free(chunk);
        free(chunk_and); free(chunk_or); free(chunk_asc);
        free(bloc); free(bcnt);
        return;
    }

    int ps, rb, lo, hv;
    choose_layout(varies, &ps, &rb, &lo, &hv);
    c.part_shift = ps;
    c.rem_bits = rb;
    c.lo_bits = lo;
    c.hist_valid = hv;

    if (!hv) run_stage(&c, stage_rehist);

    /* 全局前缀和：blo[d] 为桶 d 起点；cursor[t][d] 为线程 t 在桶 d
     * 内的起始写位置（= blo[d] + 前 t 个线程的直方图计数之和）。 */
    size_t total = 0, bmax = 0;
    for (unsigned d = 0; d < KS_BUCKETS; d++) {
        size_t base = total;
        size_t acc = 0;
        for (int t = 0; t < nth; t++) {
            cursor[(size_t)t * KS_BUCKETS + d] = base + acc;
            acc += hist[(size_t)t * KS_BUCKETS + d];
        }
        blo[d] = base;
        total += acc;
        if (acc > bmax) bmax = acc;
    }
    blo[KS_BUCKETS] = total;
    c.bmax = bmax < 2 ? 2 : bmax;

    /* 每个工作线程一份桶内 scratch。任一分配失败则走单线程兜底。 */
    int scratch_ok = 1;
    for (int t = 0; t < nth; t++) {
        bloc[t] = (uint64_t *)malloc(c.bmax * sizeof(uint64_t));
        bcnt[t] = (uint32_t *)malloc(KS_DIGITS * sizeof(uint32_t));
        if (!bloc[t] || !bcnt[t]) { scratch_ok = 0; break; }
    }

    /* 阶段 2：稳定分散。 */
    run_stage(&c, stage_scatter);

    /* 阶段 3：桶内排序。 */
    if (scratch_ok) {
        run_stage(&c, stage_buckets);
        for (int t = 0; t < nth; t++) { free(bloc[t]); free(bcnt[t]); }
    } else {
        for (int t = 0; t < nth; t++) { free(bloc[t]); free(bcnt[t]); }
        buckets_serial_fallback(&c);
    }

    free(blo); free(hist); free(cursor); free(chunk);
    free(chunk_and); free(chunk_or); free(chunk_asc);
    free(bloc); free(bcnt);
}

int ks_sort_records_int_field(void *base, size_t n,
                              size_t rec_size, size_t key_off) {
    if (base == NULL || rec_size == 0 || key_off + sizeof(int) > rec_size)
        return -1;
    if (n < 2) return 0;

    char *raw = (char *)base;
    int *keys = (int *)malloc(n * sizeof(int));
    int *idx = (int *)malloc(n * sizeof(int));
    char *moved = (char *)malloc(n * rec_size);
    if (!keys || !idx || !moved) {
        free(keys); free(idx); free(moved);
        return -1;
    }
    for (size_t i = 0; i < n; i++) {
        int key;
        memcpy(&key, raw + i * rec_size + key_off, sizeof(int));
        keys[i] = key;
        idx[i] = (int)i; /* n 超过 INT_MAX 时契约本身不适用 int 下标 */
    }
    ks_sort_by_key(keys, idx, n);
    for (size_t p = 0; p < n; p++)
        memcpy(moved + p * rec_size, raw + (size_t)idx[p] * rec_size, rec_size);
    memcpy(raw, moved, n * rec_size);
    free(keys); free(idx); free(moved);
    return 0;
}
