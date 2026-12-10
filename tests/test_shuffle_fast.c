#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <time.h>
#include "p1_shuffle_fast.h"

static uint64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static int cmp_int(const void *a, const void *b) {
    int x = *(const int *)a, y = *(const int *)b;
    return (x > y) - (x < y);
}

/* 对“输入为 0..n-1 恒等序列”的洗牌结果做直方图：每个值恰好出现一次。 */
static int identity_is_permutation(const int *a, size_t n) {
    if (n == 0) return 1;
    size_t *seen = (size_t *)calloc(n, sizeof(size_t));
    if (!seen) return 0;
    int ok = 1;
    for (size_t i = 0; i < n; i++) {
        if (a[i] < 0 || (size_t)a[i] >= n || seen[a[i]] != 0) { ok = 0; break; }
        seen[a[i]]++;
    }
    free(seen);
    return ok;
}

static int u64_identity_is_permutation(const uint64_t *a, size_t n) {
    if (n == 0) return 1;
    size_t *seen = (size_t *)calloc(n, sizeof(size_t));
    if (!seen) return 0;
    int ok = 1;
    for (size_t i = 0; i < n; i++) {
        if (a[i] >= n || seen[a[i]] != 0) { ok = 0; break; }
        seen[a[i]]++;
    }
    free(seen);
    return ok;
}

static int cmp_u64_time(const void *a, const void *b) {
    uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return (x > y) - (x < y);
}

/* 计时只覆盖 C 洗牌调用本身（数据已在常驻缓冲），返回最小/中位数 ns。 */
static void bench_kernel(size_t n, uint64_t seed, int repeat,
                         uint64_t *best_ns, uint64_t *med_ns) {
    int *a = (int *)malloc((n ? n : 1) * sizeof(int));
    uint64_t *ts = (uint64_t *)malloc((size_t)repeat * sizeof(uint64_t));
    for (size_t i = 0; i < n; i++) a[i] = (int)i;
    for (int r = 0; r < repeat; r++) {
        uint64_t t0 = now_ns();
        p1_shuffle_fast(a, n, seed);
        ts[r] = now_ns() - t0;
    }
    qsort(ts, (size_t)repeat, sizeof(uint64_t), cmp_u64_time);
    *best_ns = ts[0];
    *med_ns = ts[repeat / 2];
    free(a);
    free(ts);
}

int main(void) {
    setbuf(stdout, NULL);
    int fails = 0;
    #define CHECK(cond, msg) do { \
        if (!(cond)) { printf("FAIL: %s\n", msg); fails++; } \
        else { printf("  ok: %s\n", msg); } \
    } while (0)

    /* 1) 金向量：与 python/shuffle_spec.py 同一规范算法的固定输出 */
    printf("[1] 固定金向量（跨语言/跨机器锚点）\n");
    {
        int g[8] = {0, 1, 2, 3, 4, 5, 6, 7};
        const int expect0[8] = {1, 2, 6, 5, 4, 0, 3, 7};
        const int expect1[8] = {0, 3, 7, 1, 2, 6, 5, 4};
        const int expect7[8] = {7, 4, 6, 1, 2, 5, 0, 3};
        p1_shuffle_fast(g, 8, 0);
        CHECK(memcmp(g, expect0, sizeof g) == 0, "n=8 seed=0 金向量");
        memcpy(g, (int[8]){0,1,2,3,4,5,6,7}, sizeof g);
        p1_shuffle_fast(g, 8, 1);
        CHECK(memcmp(g, expect1, sizeof g) == 0, "n=8 seed=1 金向量");
        memcpy(g, (int[8]){0,1,2,3,4,5,6,7}, sizeof g);
        p1_shuffle_fast(g, 8, 7);
        CHECK(memcmp(g, expect7, sizeof g) == 0, "n=8 seed=7 金向量");

        int g16[16];
        for (int i = 0; i < 16; i++) g16[i] = i;
        const int expect16[16] = {1,9,5,11,2,13,12,6,14,15,7,8,10,3,4,0};
        p1_shuffle_fast(g16, 16, 0xDEADBEEFCAFEBABEULL);
        CHECK(memcmp(g16, expect16, sizeof g16) == 0, "n=16 64位大种子金向量");
    }

    /* 2) 同种子两次结果完全相同（重复运行 / 两块独立缓冲） */
    printf("[2] 同种子可复现\n");
    {
        size_t sizes[] = {2, 3, 7, 64, 2000};
        uint64_t seeds[] = {0, 1, 7, 20261210ULL, 0x123456789ABCDEF0ULL};
        for (size_t si = 0; si < sizeof sizes / sizeof sizes[0]; si++) {
            size_t n = sizes[si];
            int *b1 = (int *)malloc(n * sizeof(int));
            int *b2 = (int *)malloc(n * sizeof(int));
            for (size_t k = 0; k < sizeof seeds / sizeof seeds[0]; k++) {
                for (size_t i = 0; i < n; i++) { b1[i] = (int)i; b2[i] = (int)i; }
                p1_shuffle_fast(b1, n, seeds[k]);
                p1_shuffle_fast(b2, n, seeds[k]);
                if (memcmp(b1, b2, n * sizeof(int)) != 0) {
                    printf("FAIL: 同种子结果不一致 n=%zu seed=%llu\n", n,
                           (unsigned long long)seeds[k]);
                    fails++;
                }
                /* 同一缓冲再洗一次（重置输入后）仍应得到同一结果 */
                for (size_t i = 0; i < n; i++) b1[i] = (int)i;
                p1_shuffle_fast(b1, n, seeds[k]);
                if (memcmp(b1, b2, n * sizeof(int)) != 0) {
                    printf("FAIL: 重复调用结果不一致 n=%zu seed=%llu\n", n,
                           (unsigned long long)seeds[k]);
                    fails++;
                }
            }
            free(b1); free(b2);
        }
        CHECK(fails == 0, "所有规模/种子下同种子逐元素一致");
    }

    /* 3) 排列性质：每个元素出现且仅出现一次（恒等序列直方图 + 任意数据排序对拍） */
    printf("[3] 排列性质\n");
    {
        size_t edge[] = {0, 1, 2, 3, 4, 5, 8, 16, 23, 24, 25, 64, 100, 1000, 2000};
        uint64_t seeds[] = {0, 1, 42, 20261211ULL, 0xFFFFFFFFFFFFFFFFULL};
        int perm_ok = 1, multiset_ok = 1;
        for (size_t e = 0; e < sizeof edge / sizeof edge[0]; e++) {
            size_t n = edge[e];
            int *a = (int *)malloc((n ? n : 1) * sizeof(int));
            int *base = (int *)malloc((n ? n : 1) * sizeof(int));
            int *ref = (int *)malloc((n ? n : 1) * sizeof(int));
            for (size_t i = 0; i < n; i++) { a[i] = (int)i; base[i] = ((i * 37) % 100) - 50; }
            for (size_t k = 0; k < sizeof seeds / sizeof seeds[0]; k++) {
                for (size_t i = 0; i < n; i++) a[i] = (int)i;
                p1_shuffle_fast(a, n, seeds[k]);
                if (!identity_is_permutation(a, n)) {
                    printf("FAIL: 非排列 n=%zu seed=%llu\n", n, (unsigned long long)seeds[k]);
                    perm_ok = 0; fails++;
                }
                memcpy(a, base, n * sizeof(int));
                memcpy(ref, base, n * sizeof(int));
                p1_shuffle_fast(a, n, seeds[k]);
                qsort(ref, n, sizeof(int), cmp_int);
                int *srt = (int *)malloc(n * sizeof(int));
                memcpy(srt, a, n * sizeof(int));
                qsort(srt, n, sizeof(int), cmp_int);
                if (memcmp(srt, ref, n * sizeof(int)) != 0) {
                    printf("FAIL: 多重集合改变 n=%zu seed=%llu\n", n, (unsigned long long)seeds[k]);
                    multiset_ok = 0; fails++;
                }
                free(srt);
            }
            free(a); free(base); free(ref);
        }
        CHECK(perm_ok, "恒等序列洗牌后 0..n-1 各出现一次（含 n=0/1）");
        CHECK(multiset_ok, "含负数/重复的数据洗牌后多重集合不变");
    }

    /* 4) n=1 结果不变（任意值、任意种子）；n=0 不崩溃 */
    printf("[4] 边界 n=1 / n=0\n");
    {
        int v = -123456789;
        int one[1] = {v};
        p1_shuffle_fast(one, 1, 0xABCDEF0123456789ULL);
        CHECK(one[0] == v, "n=1 唯一元素原样不变");
        int one2[1] = {7};
        p1_shuffle_fast(one2, 1, 0);
        CHECK(one2[0] == 7, "n=1 seed=0 也不变");
        p1_shuffle_fast(NULL, 0, 1);
        int empty[1] = {0};
        p1_shuffle_fast(empty, 0, 1);
        CHECK(1, "n=0（含 NULL）安全返回");
    }

    /* 5) 不同种子结果不同（n=64，64 个种子两两不同；另有大种子抽检） */
    printf("[5] 不同种子产生不同排列\n");
    {
        enum { NS = 64, N = 64 };
        int outs[NS][N];
        for (int s = 0; s < NS; s++) {
            for (int i = 0; i < N; i++) outs[s][i] = i;
            p1_shuffle_fast(outs[s], N, (uint64_t)s);
        }
        int distinct = 1;
        for (int s1 = 0; s1 < NS && distinct; s1++)
            for (int s2 = s1 + 1; s2 < NS; s2++)
                if (memcmp(outs[s1], outs[s2], sizeof outs[s1]) == 0) {
                    printf("FAIL: seed %d 与 %d 排列相同\n", s1, s2);
                    distinct = 0; fails++;
                }
        CHECK(distinct, "seed 0..63 在 n=64 下两两不同");
        int a[64], b[64];
        for (int i = 0; i < 64; i++) { a[i] = i; b[i] = i; }
        p1_shuffle_fast(a, 64, 0x1111111111111111ULL);
        p1_shuffle_fast(b, 64, 0x2222222222222222ULL);
        CHECK(memcmp(a, b, sizeof a) != 0, "两个 64 位大种子结果不同");
    }

    /* 6) u64 路径与 perm 路径：排列正确且交换序列与 int 核心一致 */
    printf("[6] uint64 与 perm 入口\n");
    {
        enum { N = 1000 };
        uint64_t u[1000];
        size_t perm[1000];
        int id[1000];
        for (size_t i = 0; i < N; i++) { u[i] = i; id[i] = (int)i; }
        p1_shuffle_fast_u64(u, N, 987654321ULL);
        p1_shuffle_perm(perm, N, 987654321ULL);
        p1_shuffle_fast(id, N, 987654321ULL);
        int ok = u64_identity_is_permutation(u, N);
        for (size_t i = 0; i < N; i++)
            if (u[i] != perm[i] || (int)perm[i] != id[i]) ok = 0;
        CHECK(ok, "u64/perm/int 三入口同种子给出同一排列且为合法排列");
    }

    /* 7) 性能硬指标（C 调用口径，best-of 多轮） */
    printf("[7] 性能预算（C 核心，best/median）\n");
    {
        uint64_t best, med;
        bench_kernel(2000, 7, 300, &best, &med);
        printf("  n=2000   best=%8.3f us  med=%8.3f us  预算 10 us\n",
               best / 1000.0, med / 1000.0);
        CHECK(best <= 10000ull, "n=2000 单次洗牌 best <= 10us");
        bench_kernel(1000000, 7, 20, &best, &med);
        printf("  n=1000000 best=%8.3f ms  med=%8.3f ms  预算 10 ms\n",
               best / 1e6, med / 1e6);
        CHECK(best <= 10000000ull, "n=1000000 单次洗牌 best <= 10ms");
    }

    printf("\ntest_shuffle_fast fails=%d\n", fails);
    return fails ? 1 : 0;
}
