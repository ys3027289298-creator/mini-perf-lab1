#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include "perf1.h"
#include "dedup_fast.h"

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

    /* ---- 快速去重：顺序保留 + 复用表 + 原地 ---- */
    {
        int du[10] = {1, 1, 2, 2, 3, 1, 1, 4, 4, 4}, do_[10];
        int expect[4] = {1, 2, 3, 4};
        size_t m = p1_dedup_fast(du, 10, do_);
        if (m != 4 || memcmp(do_, expect, sizeof expect) != 0) {
            printf("dedup_fast: 顺序保留不对 (m=%zu)\n", m); fails++;
        }
        if (p1_dedup_fast(NULL, 0, do_) != 0) { printf("dedup_fast: 空输入不对\n"); fails++; }

        /* 负整数 + INT_MIN/INT_MAX，验证哈希转换不丢值 */
        int edge[6] = {INT32_MIN, INT32_MAX, 0, -1, INT32_MIN, INT32_MAX}, eo[6];
        int eexpect[4] = {INT32_MIN, INT32_MAX, 0, -1};
        m = p1_dedup_fast(edge, 6, eo);
        if (m != 4 || memcmp(eo, eexpect, sizeof eexpect) != 0) {
            printf("dedup_fast: 边界值不对\n"); fails++;
        }

        /* 原地去重 */
        int inplace[10];
        memcpy(inplace, du, sizeof du);
        m = p1_dedup_fast(inplace, 10, inplace);
        if (m != 4 || memcmp(inplace, expect, sizeof expect) != 0) {
            printf("dedup_fast: 原地去重不对\n"); fails++;
        }

        /* 复用表：reset 后必须把上批数据忘干净，且跨批顺序正确 */
        p1_dedup_table *t = p1_dedup_table_new(0);
        if (!t) { printf("dedup_fast: 建表失败\n"); fails++; }
        else {
            int b1[6] = {5, 5, 5, 2, 9, 2}, o1[6];
            int e1[3] = {5, 2, 9};
            m = p1_dedup_table_run(t, b1, 6, o1);
            if (m != 3 || memcmp(o1, e1, sizeof e1) != 0) {
                printf("dedup_fast: 复用表第一批不对\n"); fails++;
            }
            p1_dedup_table_reset(t);
            int b2[5] = {9, 7, 5, 7, 9}, o2[5];
            int e2[3] = {9, 7, 5};
            m = p1_dedup_table_run(t, b2, 5, o2);
            if (m != 3 || memcmp(o2, e2, sizeof e2) != 0) {
                printf("dedup_fast: reset 后未清干净\n"); fails++;
            }

            /* 扩容路径：小容量提示，灌入超过初始负载上限的数据 */
            p1_dedup_table_reset(t);
            enum { BIG = 10000 };
            int *big = (int *)malloc(BIG * sizeof(int));
            int *bo = (int *)malloc(BIG * sizeof(int));
            if (!big || !bo) { printf("dedup_fast: 扩容测试分配失败\n"); fails++; }
            else {
                for (int i = 0; i < BIG; i++) big[i] = (i * 131) % 4096;
                m = p1_dedup_table_run(t, big, BIG, bo);
                if (m != 4096) { printf("dedup_fast: 扩容后条数不对 m=%zu\n", m); fails++; }
                /* 与稳定参考实现逐元素比对（保留首次出现顺序） */
                int *ref = (int *)malloc(BIG * sizeof(int));
                size_t ref_m = p1_stable_dedup(big, BIG, ref);
                if (m != ref_m || memcmp(bo, ref, m * sizeof(int)) != 0) {
                    printf("dedup_fast: 扩容后顺序/内容与参考不一致\n"); fails++;
                }
                free(ref);
            }
            free(big); free(bo);
            p1_dedup_table_free(t);
        }

        /* 与慢实现的结果对照：多组随机/重复模式 */
        srand(1234);
        for (int trial = 0; trial < 50; trial++) {
            int k = 1 + (int)(rand() % 500);
            int *x = (int *)malloc(k * sizeof(int));
            int *o = (int *)malloc(k * sizeof(int));
            int *r = (int *)malloc(k * sizeof(int));
            int span = 1 + (int)(rand() % (k + 10));
            for (int i = 0; i < k; i++) x[i] = (rand() % span) - span / 2;
            size_t mf = p1_dedup_fast(x, (size_t)k, o);
            size_t mr = p1_stable_dedup(x, (size_t)k, r);
            if (mf != mr || memcmp(o, r, mf * sizeof(int)) != 0) {
                printf("dedup_fast: 随机对照失败 trial=%d k=%d\n", trial, k); fails++;
            }
            free(x); free(o); free(r);
        }
    }

    printf("fails=%d\n", fails);
    return fails ? 1 : 0;
}
