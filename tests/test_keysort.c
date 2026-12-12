/*
 * keysort 快内核的正确性测试：题面五条契约中的 C1~C4 + 稳定参考对拍
 * + 边界/多线程路径 + 通用定长记录（含"只有一个字段"）。
 * 21M 性能与计时门槛在 tests/accept_keysort.c。
 *
 * 参考编码：每条原始记录编码成 64 位 (翻转符号位后的 key, 原始下标)，
 * 按无符号升序 qsort；同 key 按下标升序正是"稳定升序"。
 */
#include "keysort_fast.h"

#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int fails = 0;

#define FAILF(tag, ...)                 \
    do {                                \
        printf("FAIL [%s] ", (tag));    \
        printf(__VA_ARGS__);            \
        printf("\n");                   \
        fails++;                        \
    } while (0)

static uint64_t rec_encode(int key, int idx) {
    return ((uint64_t)((uint32_t)key ^ 0x80000000u) << 32) | (uint32_t)idx;
}

static int cmp_rec(const void *a, const void *b) {
    uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return (x > y) - (x < y);
}

/* 用原始 keys 生成稳定参考，再与排序后的 keys/vals 逐条比对。 */
static void verify_reference(const int *orig, const int *keys,
                            const int *vals, size_t n, const char *tag) {
    uint64_t *ref = (uint64_t *)malloc(n * sizeof(uint64_t));
    if (!ref) { FAILF(tag, "oom"); return; }
    for (size_t i = 0; i < n; i++) ref[i] = rec_encode(orig[i], (int)i);
    qsort(ref, n, sizeof(uint64_t), cmp_rec);
    for (size_t i = 0; i < n; i++) {
        int want_key = (int)((uint32_t)(ref[i] >> 32) ^ 0x80000000u);
        int want_val = (int)(uint32_t)ref[i];
        if (keys[i] != want_key || vals[i] != want_val) {
            FAILF(tag, "mismatch at %zu: got (%d,%d) want (%d,%d)",
                  i, keys[i], vals[i], want_key, want_val);
            break;
        }
    }
    free(ref);
}

/* 跑一个配对数组用例，逐条核对 C1~C3 与稳定参考。 */
static void run_pairs(int *keys, int *vals, size_t n, const char *tag) {
    int *orig = (int *)malloc(n * sizeof(int));
    if (!orig) { FAILF(tag, "oom"); return; }
    memcpy(orig, keys, n * sizeof(int));
    for (size_t i = 0; i < n; i++) vals[i] = (int)i;

    ks_sort_by_key(keys, vals, n);

    for (size_t i = 0; i < n; i++) {
        if (vals[i] < 0 || (size_t)vals[i] >= n) {
            FAILF(tag, "val range at %zu: %d", i, vals[i]);
            free(orig);
            return;
        }
        if (keys[i] != orig[vals[i]]) {
            FAILF(tag, "pair broken at %zu: key=%d val=%d carries key=%d",
                  i, keys[i], vals[i], orig[vals[i]]);
            free(orig);
            return;
        }
    }
    for (size_t i = 1; i < n; i++) {
        if (keys[i - 1] > keys[i]) {
            FAILF(tag, "not ascending at %zu: %d > %d", i, keys[i - 1], keys[i]);
            free(orig);
            return;
        }
    }
    int all_equal = 1;
    for (size_t i = 1; i < n; i++)
        if (orig[i] != orig[0]) { all_equal = 0; break; }
    if (all_equal) {
        for (size_t i = 0; i < n; i++)
            if (vals[i] != (int)i) {
                FAILF(tag, "equal-key order changed at %zu: val=%d", i, vals[i]);
                free(orig);
                return;
            }
    }
    verify_reference(orig, keys, vals, n, tag);
    free(orig);
}

static uint64_t g_rng = 0x9e3779b97f4a7c15ULL;
static uint32_t rnd32(void) {
    g_rng ^= g_rng << 13;
    g_rng ^= g_rng >> 7;
    g_rng ^= g_rng << 17;
    return (uint32_t)(g_rng >> 32);
}
static int rnd_key(int mode) {
    switch (mode) {
        case 0: return (int)rnd32();                    /* 全随机（含负数/极值附近） */
        case 1: return (int)(rnd32() % 2);              /* 两值 */
        case 2: return (int)(rnd32() % 16);             /* 少值多重复 */
        case 3: return (int)(rnd32() % 1000000);         /* 百万值域 */
        case 4: return 7;                               /* 全等 */
        case 5: return (int)(0u - rnd32());              /* 偏负 */
        case 6: return (rnd32() & 1u) ? INT_MAX : INT_MIN; /* 极值 */
        case 7: return (int)(rnd32() % 4096);            /* 小值域密集重复 */
        default: return (int)rnd32();
    }
}

static void case_shape(size_t n, int mode, const char *tag) {
    int *keys = (int *)malloc(n * sizeof(int));
    int *vals = (int *)malloc(n * sizeof(int));
    if (!keys || !vals) { FAILF(tag, "oom"); free(keys); free(vals); return; }
    for (size_t i = 0; i < n; i++) keys[i] = rnd_key(mode);
    run_pairs(keys, vals, n, tag);
    free(keys);
    free(vals);
}

static void case_monotone(size_t n, int descending, const char *tag) {
    int *keys = (int *)malloc(n * sizeof(int));
    int *vals = (int *)malloc(n * sizeof(int));
    if (!keys || !vals) { FAILF(tag, "oom"); free(keys); free(vals); return; }
    for (size_t i = 0; i < n; i++)
        keys[i] = descending ? (int)(n - i) : (int)i;
    run_pairs(keys, vals, n, tag);
    free(keys);
    free(vals);
}

/* 通用定长记录：多字段结构体 + 只有一个字段两种布局。 */
typedef struct {
    int key;
    int payload;
    char tag[8];
} Rec2;

static void test_record_structs(void) {
    /* 多字段：按第一个 int 字段排序，整条记录跟随。 */
    enum { N = 1000 };
    Rec2 *r = (Rec2 *)malloc(N * sizeof(Rec2));
    Rec2 *orig = (Rec2 *)malloc(N * sizeof(Rec2));
    if (!r || !orig) { FAILF("rec2", "oom"); return; }
    for (int i = 0; i < N; i++) {
        r[i].key = ((i * 1103515245u + 12345u) >> 16) % 97; /* 大量重复键 */
        r[i].payload = i;
        memcpy(r[i].tag, "REC", 4);
    }
    memcpy(orig, r, N * sizeof(Rec2));
    if (ks_sort_records_int_field(r, N, sizeof(Rec2), offsetof(Rec2, key)) != 0)
        FAILF("rec2", "sort returned error");
    int ok = 1;
    for (int i = 1; i < N; i++)
        if (r[i - 1].key > r[i].key) ok = 0;
    for (int i = 0; i < N; i++) {
        int p = r[i].payload;
        if (p < 0 || p >= N || r[i].key != orig[p].key ||
            memcmp(r[i].tag, orig[p].tag, 8) != 0) { ok = 0; break; }
    }
    /* 重复键稳定：同 key 内 payload（原下标）必须递增。 */
    for (int i = 1; i < N; i++)
        if (r[i - 1].key == r[i].key && r[i - 1].payload > r[i].payload) ok = 0;
    if (!ok) FAILF("rec2", "多字段记录排序/配对/稳定性错误");
    free(r); free(orig);

    /* 只有一个字段：定长 4 字节 int 数组，key_off=0。 */
    enum { M = 5000 };
    int *one = (int *)malloc(M * sizeof(int));
    int *one_orig = (int *)malloc(M * sizeof(int));
    if (!one || !one_orig) { FAILF("rec1", "oom"); return; }
    for (int i = 0; i < M; i++) one[i] = (int)((i * 37) % 13) - 6; /* 全是重复 */
    memcpy(one_orig, one, M * sizeof(int));
    if (ks_sort_records_int_field(one, M, sizeof(int), 0) != 0)
        FAILF("rec1", "sort returned error");
    for (int i = 1; i < M; i++)
        if (one[i - 1] > one[i]) { FAILF("rec1", "单字段未升序 at %d", i); break; }
    /* 单字段 + 全相同：顺序（值）不变无法从值区分，这里验证不丢值且有序；
     * 稳定性由配对数组路径的全等用例严格保证。 */
    int counts[13] = {0};
    for (int i = 0; i < M; i++) counts[one[i] + 6]++;
    for (int v = -6; v <= 6; v++) {
        int want = 0;
        for (int i = 0; i < M; i++) if (one_orig[i] == v) want++;
        if (counts[v + 6] != want) { FAILF("rec1", "值 %d 计数变化", v); break; }
    }
    free(one); free(one_orig);

    /* 非法参数必须报错而不是崩溃。 */
    int x[2] = {1, 2};
    if (ks_sort_records_int_field(NULL, 2, 4, 0) != -1) FAILF("rec-arg", "NULL base");
    if (ks_sort_records_int_field(x, 2, 0, 0) != -1) FAILF("rec-arg", "zero size");
    if (ks_sort_records_int_field(x, 2, 4, 2) != -1) FAILF("rec-arg", "offset oob");
    if (ks_sort_records_int_field(x, 0, 4, 0) != 0) FAILF("rec-arg", "n=0 should be ok");
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);

    /* C4 边界：空 / 单条 / 两条。 */
    {
        int k[1] = {42}, v[1] = {0};
        ks_sort_by_key(k, v, 0);
        ks_sort_by_key(k, v, 1);
        if (k[0] != 42 || v[0] != 0) FAILF("n<=1", "single record changed");
        int k2[2] = {2, 1}, v2[2] = {0, 1};
        ks_sort_by_key(k2, v2, 2);
        if (!(k2[0] == 1 && k2[1] == 2 && v2[0] == 1 && v2[1] == 0))
            FAILF("n=2", "two records: %d/%d %d/%d", k2[0], v2[0], k2[1], v2[1]);
        ks_sort_by_key(NULL, v2, 2); /* 空指针必须安全返回，不崩溃 */
        ks_sort_by_key(NULL, NULL, 0);
    }

    /* C3 全等键（含并行规模）：vals 必须原样为 0..n-1。 */
    {
        size_t n = 400000;
        int *k = (int *)malloc(n * sizeof(int));
        int *v = (int *)malloc(n * sizeof(int));
        if (k && v) {
            for (size_t i = 0; i < n; i++) { k[i] = INT_MIN; v[i] = (int)i; }
            ks_sort_by_key(k, v, n);
            for (size_t i = 0; i < n; i++)
                if (k[i] != INT_MIN || v[i] != (int)i) {
                    FAILF("all-equal", "order/key changed at %zu", i);
                    break;
                }
        } else FAILF("all-equal", "oom");
        free(k); free(v);
    }

    /* 已升序 / 完全逆序，单线程与并行规模。 */
    case_monotone(200000, 0, "sorted-up");
    case_monotone(200000, 1, "sorted-down");
    case_monotone(400000, 0, "sorted-up-par");
    case_monotone(400000, 1, "sorted-down-par");

    /* 形状 × 规模：覆盖插入小桶、单线程(<262144)与并行两条路径。 */
    static const size_t sizes[] = {3, 31, 32, 33, 39, 40, 41, 1000, 65536,
                                   262143, 262144, 262145, 300000, 1000000, 4000000};
    for (size_t si = 0; si < sizeof(sizes) / sizeof(sizes[0]); si++) {
        for (int mode = 0; mode <= 7; mode++) {
            char tag[64];
            snprintf(tag, sizeof(tag), "n=%zu mode=%d", sizes[si], mode);
            case_shape(sizes[si], mode, tag);
            if (fails > 20) { printf("too many failures, stop\n"); return 1; }
        }
    }

    /* 强制线程数：1（纯串行流水线）/ 2 / 4 / 16 都要过同一批形状。 */
    int thread_cases[] = {1, 2, 4, 16};
    for (unsigned ti = 0; ti < sizeof(thread_cases) / sizeof(thread_cases[0]); ti++) {
        ks_set_threads(thread_cases[ti]);
        case_shape(500000, 0, "forced-random");
        case_shape(500000, 2, "forced-dup16");
        case_shape(500000, 6, "forced-extremes");
        case_shape(300000, 7, "forced-dup4096");
    }
    ks_set_threads(0);

    test_record_structs();

    printf("test_keysort: fails=%d (kernel=%s default_threads=%d)\n",
           fails, ks_kernel_name(), ks_threads());
    return fails ? 1 : 0;
}
