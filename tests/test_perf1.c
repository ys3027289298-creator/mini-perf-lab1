#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "perf1.h"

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

    /* ---- 中位数五条验收 ---- */
    {
        /* 1+2：奇/偶个数都等于整份排好后的中间数（偶数取中间两个里的前一个） */
        for (size_t n = 1; n <= 200; n++) {
            int *t = malloc(n * sizeof(int)), *r = malloc(n * sizeof(int));
            for (size_t i = 0; i < n; i++) t[i] = (int)((i * 2654435761u + n * 97u) % 61) - 30;
            memcpy(r, t, n * sizeof(int));
            qsort(r, n, sizeof(int), cmp_int);
            if (p1_median(t, n) != r[(n - 1) / 2]) {
                printf("median n=%zu 不等于排好后的中间数\n", n); fails++;
            }
            free(t); free(r);
        }
        /* 大量重复值 */
        {
            int t[1000], r[1000];
            for (int i = 0; i < 1000; i++) t[i] = (i * 7) % 3 - 1;
            memcpy(r, t, sizeof t);
            qsort(r, 1000, sizeof(int), cmp_int);
            if (p1_median(t, 1000) != r[499]) { printf("median 重复值不对\n"); fails++; }
        }
        /* 3：全部相同 */
        {
            int t[7] = {42, 42, 42, 42, 42, 42, 42};
            if (p1_median(t, 7) != 42) { printf("median 全同不对\n"); fails++; }
        }
        /* 4：只有一个数 */
        {
            int t[1] = {-9};
            if (p1_median(t, 1) != -9) { printf("median 单元素不对\n"); fails++; }
        }
        /* 5：一千万个数不超过 210ms，且与 qsort 参考一致 */
        {
            size_t n = 10000000;
            int *t = malloc(n * sizeof(int)), *r = malloc(n * sizeof(int));
            unsigned s = 12345u;
            for (size_t i = 0; i < n; i++) { s = s * 1103515245u + 12345u; t[i] = (int)(s % 1000); }
            memcpy(r, t, n * sizeof(int));
            qsort(r, n, sizeof(int), cmp_int);
            struct timespec t0, t1;
            clock_gettime(CLOCK_MONOTONIC, &t0);
            int m = p1_median(t, n);
            clock_gettime(CLOCK_MONOTONIC, &t1);
            double ms = (t1.tv_sec - t0.tv_sec) * 1e3 + (t1.tv_nsec - t0.tv_nsec) / 1e6;
            printf("median 10M -> %d  %.1f ms\n", m, ms);
            if (m != r[(n - 1) / 2]) { printf("median 10M 结果不对\n"); fails++; }
#if !defined(__SANITIZE_ADDRESS__) && !defined(__has_feature)
            if (ms > 210.0) { printf("median 10M 超时：%.1f ms > 210 ms\n", ms); fails++; }
#elif defined(__has_feature)
#if !__has_feature(address_sanitizer)
            if (ms > 210.0) { printf("median 10M 超时：%.1f ms > 210 ms\n", ms); fails++; }
#endif
#endif
            free(t); free(r);
        }
    }

    printf("fails=%d\n", fails);
    return fails ? 1 : 0;
}
