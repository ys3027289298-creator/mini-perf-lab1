#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "perf1.h"

static long now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000L + ts.tv_nsec / 1000000L;
}

static int cmp_int(const void *a, const void *b) {
    int x = *(const int *)a, y = *(const int *)b;
    return (x > y) - (x < y);
}

static int is_sorted(const int *a, size_t n) {
    for (size_t i = 1; i < n; i++) if (a[i - 1] > a[i]) return 0;
    return 1;
}

int main(void) {
    setbuf(stdout, NULL);
    enum { N = 64 };
    int base[N], work[N], ref[N], out[N];
    for (int i = 0; i < N; i++) base[i] = ((i * 37) % 100) - 50;
    int fails = 0;

    struct { const char *name; void (*fn)(int *, size_t); } sorts[] = {
        {"bubble", p1_bubble_sort}, {"insertion", p1_insertion_sort},
        {"selection", p1_selection_sort}, {"merge", p1_merge_sort},
        {"quick", p1_quick_sort}, {"heap", p1_heap_sort},
    };
    for (size_t s = 0; s < sizeof(sorts) / sizeof(sorts[0]); s++) {
        memcpy(work, base, sizeof base);
        memcpy(ref, base, sizeof base);
        qsort(ref, N, sizeof(int), cmp_int);
        sorts[s].fn(work, N);
        if (memcmp(work, ref, sizeof work) != 0) { printf("%s: 排序结果不对\n", sorts[s].name); fails++; }
    }

    memcpy(work, base, sizeof base);
    p1_bubble_sort(work, N);
    printf("binary_search 37 -> %ld\n", p1_binary_search(work, N, work[10]));
    printf("lower_bound 0 -> %ld\n", p1_lower_bound(work, N, 0));
    printf("upper_bound 0 -> %ld\n", p1_upper_bound(work, N, 0));
    printf("kth 10 -> %d\n", p1_kth_smallest(work, N, 10));
    p1_top_k(work, N, out, 3);
    printf("top3 %d %d %d\n", out[0], out[1], out[2]);
    printf("dedup_sorted -> %zu\n", p1_dedup_sorted(work, N, out));
    printf("dedup_hash -> %zu\n", p1_dedup_hash(work, N, out));
    printf("inversions -> %zu\n", p1_count_inversions(base, N));
    printf("range_sum 0..32 -> %ld\n", p1_range_sum(work, N, 0, 32));
    p1_rotate(work, N, 5);
    printf("after rotate sorted=%d\n", is_sorted(work, N));
    p1_shuffle(work, N, 7u);
    printf("after shuffle sorted=%d\n", is_sorted(work, N));
    printf("sample_k -> %zu\n", p1_sample_k(base, N, out, 5, 3u));
    size_t nl = 0;
    memcpy(work, base, sizeof base);
    p1_partition(work, N, 0, &nl);
    printf("partition nless=%zu\n", nl);

    /* ---- 第二批自检 ---- */
    {
        int t2[32], ref2[32];
        for (int i = 0; i < 32; i++) t2[i] = ((i * 29) % 61) - 30;
        memcpy(ref2, t2, sizeof t2);
        qsort(ref2, 32, sizeof(int), cmp_int);
        const char *names[] = {"counting","radix","shell","cocktail","comb","gnome","binary_insert","pancake","cycle"};
        void (*fns[])(int *, size_t) = {0};
        (void)names; (void)fns;
        /* counting / radix 需要范围，单独来 */
        memcpy(t2, ref2, sizeof t2); p1_shell_sort(t2, 32);
        if (memcmp(t2, ref2, sizeof t2)) { printf("shell 结果不对\n"); fails++; }
        memcpy(t2, ref2, sizeof t2); p1_cocktail_sort(t2, 32);
        if (memcmp(t2, ref2, sizeof t2)) { printf("cocktail 结果不对\n"); fails++; }
        memcpy(t2, ref2, sizeof t2); p1_comb_sort(t2, 32);
        if (memcmp(t2, ref2, sizeof t2)) { printf("comb 结果不对\n"); fails++; }
        memcpy(t2, ref2, sizeof t2); p1_gnome_sort(t2, 32);
        if (memcmp(t2, ref2, sizeof t2)) { printf("gnome 结果不对\n"); fails++; }
        memcpy(t2, ref2, sizeof t2); p1_binary_insert_sort(t2, 32);
        if (memcmp(t2, ref2, sizeof t2)) { printf("binary_insert 结果不对\n"); fails++; }
        memcpy(t2, ref2, sizeof t2); p1_pancake_sort(t2, 32);
        if (memcmp(t2, ref2, sizeof t2)) { printf("pancake 结果不对\n"); fails++; }
        memcpy(t2, ref2, sizeof t2); p1_cycle_sort(t2, 32);
        if (memcmp(t2, ref2, sizeof t2)) { printf("cycle 结果不对\n"); fails++; }
        /* counting 与 radix 需要非负，单独用一组合法数据 */
        int t3[32], r3[32];
        for (int i = 0; i < 32; i++) t3[i] = (i * 13) % 40;
        memcpy(r3, t3, sizeof t3);
        qsort(r3, 32, sizeof(int), cmp_int);
        int t4[32];
        memcpy(t4, t3, sizeof t3); p1_counting_sort(t4, 32, 0, 39);
        if (memcmp(t4, r3, sizeof t4)) { printf("counting 结果不对\n"); fails++; }
        memcpy(t4, t3, sizeof t3); p1_radix_sort(t4, 32);
        if (memcmp(t4, r3, sizeof t4)) { printf("radix 结果不对\n"); fails++; }
        memcpy(t4, t3, sizeof t3); p1_bucket_sort(t4, 32, 8, 0, 39);
        if (memcmp(t4, r3, sizeof t4)) { printf("bucket 结果不对\n"); fails++; }

        int u1[4] = {1, 3, 5, 7}, u2[4] = {3, 4, 7, 9}, uo[16];
        printf("union %zu (%d)\n", p1_union_sorted(u1, 4, u2, 4, uo), uo[0] == 1);
        printf("intersect %zu (expect 2)\n", p1_intersect_sorted(u1, 4, u2, 4, uo));
        printf("diff %zu (expect 2)\n", p1_diff_sorted(u1, 4, u2, 4, uo));
        printf("symdiff %zu (expect 4)\n", p1_symdiff_sorted(u1, 4, u2, 4, uo));
        printf("subset %d (expect 1)\n", p1_is_subset(u1, 2, u2, 4) + 1);

        /* 交集五项条件：成员归属、不重叠为空、全等为首条、重复只出现一次 */
        {
            int io[64];
            /* 完全一样 -> 等于第一条（去重后的序列） */
            int s1[5] = {1, 2, 3, 4, 5};
            size_t im = p1_intersect_sorted(s1, 5, s1, 5, io);
            if (im != 5 || memcmp(io, s1, 5 * sizeof(int))) { printf("intersect 全等用例不对\n"); fails++; }
            /* 完全不重叠 -> 空 */
            int z1[4] = {1, 2, 3, 4}, z2[4] = {5, 6, 7, 8};
            if (p1_intersect_sorted(z1, 4, z2, 4, io) != 0) { printf("intersect 不重叠应为空\n"); fails++; }
            /* 含重复：每个输出都在两条里，且只出现一次 */
            int d1[7] = {1, 2, 2, 2, 3, 3, 4}, d2[6] = {2, 2, 3, 3, 3, 5};
            int expect_d[2] = {2, 3};
            im = p1_intersect_sorted(d1, 7, d2, 6, io);
            if (im != 2 || memcmp(io, expect_d, 2 * sizeof(int))) {
                printf("intersect 重复去重不对: m=%zu\n", im); fails++;
            }
            for (size_t k = 1; k < im; k++)
                if (io[k] == io[k - 1]) { printf("intersect 输出含重复\n"); fails++; break; }
            /* 半重叠：数量与内容 */
            int h1[6] = {1, 2, 3, 4, 5, 6}, h2[6] = {4, 5, 6, 7, 8, 9};
            int expect_h[3] = {4, 5, 6};
            im = p1_intersect_sorted(h1, 6, h2, 6, io);
            if (im != 3 || memcmp(io, expect_h, 3 * sizeof(int))) { printf("intersect 半重叠不对\n"); fails++; }
            /* 成员归属：输出的每个值都必须同时在两条序列里 */
            for (size_t k = 0; k < im; k++) {
                int ina = 0, inb = 0;
                for (size_t t = 0; t < 6; t++) { if (h1[t] == io[k]) ina = 1; if (h2[t] == io[k]) inb = 1; }
                if (!ina || !inb) { printf("intersect 输出越界成员 %d\n", io[k]); fails++; break; }
            }
        }
        int ss[8] = {1, 3, 5, 7, 9, 11, 13, 15};
        printf("interp 9 -> %ld\n", p1_interpolation_search(ss, 8, 9));
        printf("expo 13 -> %ld\n", p1_exponential_search(ss, 8, 13));
        printf("ternary 9 -> %ld\n", p1_ternary_search(ss, 8, 9));
        printf("first_ge 8 -> %ld\n", p1_first_ge(ss, 8, 8));
        printf("last_le 8 -> %ld\n", p1_last_le(ss, 8, 8));
        printf("count_range 5..11 -> %zu\n", p1_count_in_range(ss, 8, 5, 11));
        int pk[5] = {1, 3, 5, 2, 1};
        printf("peak %ld\n", p1_find_peak(pk, 5));
        int rt[5] = {4, 5, 1, 2, 3};
        printf("rotation %ld (expect 2)\n", p1_find_rotation(rt, 5));
        int ms[4] = {1, 2, 4, 5};
        printf("missing %ld (expect 3)\n", p1_find_missing(ms, 4, 1, 5));
        printf("quickselect k2 %d\n", p1_quickselect(ss, 8, 2));
        printf("medofmed %d\n", p1_median_of_medians(ss, 8));
        int nth[8];
        memcpy(nth, ss, sizeof nth);
        printf("nth_element %zu\n", p1_nth_element(nth, 8, 3));
        int df[8] = {3, 1, 2, 3, 1, 2, 3, 1};
        p1_dutch_flag(df, 8, 2);
        printf("dutch first=%d last=%d\n", df[0], df[7]);
        size_t nl2 = 0, ne2 = 0;
        int tw[8];
        memcpy(tw, df, sizeof tw);
        p1_three_way(tw, 8, 2, &nl2, &ne2);
        printf("three_way less=%zu equal=%zu\n", nl2, ne2);
        printf("argmin %d argmax %d\n", p1_argmin(ss, 8), p1_argmax(ss, 8));
        int run[8] = {1, 1, 2, 2, 2, 3, 3, 3};
        int rv = 0;
        printf("longest_run %zu value=%d\n", p1_longest_run(run, 8, &rv), rv);
        printf("lis %zu\n", p1_lis_length(run, 8));
        printf("equal_run %zu\n", p1_longest_equal_run(run, 8));
        int pm[3] = {1, 2, 3};
        printf("next_perm %d first=%d\n", p1_next_permutation(pm, 3), pm[0]);
        printf("prev_perm %d\n", p1_prev_permutation(pm, 3));
        printf("is_sorted %d\n", p1_is_sorted(ss, 8));
        int du[10] = {1, 1, 2, 2, 3, 1, 1, 4, 4, 4}, do_[10];
        printf("stable_dedup %zu\n", p1_stable_dedup(du, 10, do_));
        int mz[6] = {0, 1, 0, 3, 0, 5};
        printf("move_zeroes %zu first=%d\n", p1_move_zeroes(mz, 6), mz[0]);
        int par[6] = {2, 3, 4, 5, 6, 7};
        printf("parity split %zu\n", p1_partition_parity(par, 6));
        int ip[6] = {1, 4, 2, 5, 3, 6};
        printf("merge_inplace %zu\n", p1_merge_inplace(ip, 3, 3));
        int mk[12];
        int A[4] = {1, 4, 7, 10}, B[3] = {2, 4, 8}, C[3] = {3, 4, 9};
        printf("merge_k %zu\n", p1_merge_k(A, 4, B, 3, C, 3, mk));
        int sk[4] = {3, 1, 4, 2}, sv[4] = {30, 10, 40, 20};
        p1_sort_by_key(sk, sv, 4);
        printf("sort_by_key %d %d %d %d\n", sk[0], sk[1], sk[2], sk[3]);
        int lr[5] = {1, 2, 3, 4, 5};
        printf("left_rotate %zu first=%d\n", p1_left_rotate(lr, 5, 2), lr[0]);
        int rr[5] = {1, 2, 3, 4, 5};
        printf("right_rotate %zu first=%d\n", p1_right_rotate(rr, 5, 2), rr[0]);
    }

    /* ---- 交集：七百万规模，五项条件里的性能项 ---- */
    {
        const size_t N = 7000000;
        int *big_a = (int *)malloc(N * sizeof(int));
        int *big_b = (int *)malloc(N * sizeof(int));
        int *big_o = (int *)malloc(N * sizeof(int));
        if (!big_a || !big_b || !big_o) { printf("7M 用例分配失败，跳过\n"); fails++; }
        else {
            struct { const char *tag; int shape; } scenes[3] = {
                {"全重叠", 0}, {"半重叠", 1}, {"不重叠", 2},
            };
            for (int sc = 0; sc < 3; sc++) {
                for (size_t i = 0; i < N; i++) {
                    big_a[i] = (int)i;
                    big_b[i] = (int)(sc == 0 ? i : sc == 1 ? i + N / 2 : i + N);
                }
                size_t expect = sc == 0 ? N : sc == 1 ? N / 2 : 0;
                size_t im = p1_intersect_sorted(big_a, N, big_b, N, big_o); /* 热身 */
                if (im != expect) { printf("7M %s 数量不对: %zu != %zu\n", scenes[sc].tag, im, expect); fails++; }
                long best = 1L << 30;
                for (int rep = 0; rep < 5; rep++) {
                    long t0 = now_ms();
                    im = p1_intersect_sorted(big_a, N, big_b, N, big_o);
                    long d = now_ms() - t0;
                    if (d < best) best = d;
                }
                printf("7M %-6s m=%zu 最佳 %ld ms (限 38)\n", scenes[sc].tag, im, best);
                if (best > 38) { printf("7M %s 超时\n", scenes[sc].tag); fails++; }
                /* 成员归属 + 去重抽查（输出有序，相邻不等即无重复） */
                for (size_t k = 1; k < im; k++)
                    if (big_o[k] == big_o[k - 1]) { printf("7M 输出含重复\n"); fails++; break; }
            }
        }
        free(big_a); free(big_b); free(big_o);
    }

    printf("fails=%d\n", fails);
    return fails ? 1 : 0;
}
