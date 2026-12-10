#include <stdio.h>
#include <stdlib.h>
#include <string.h>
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
    printf("fails=%d\n", fails);
    return fails ? 1 : 0;
}
