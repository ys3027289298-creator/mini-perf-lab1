#ifndef PERF1_H
#define PERF1_H
#include <stddef.h>

/* 排序：输入数组就地排成升序 */
void p1_bubble_sort(int *a, size_t n);
void p1_insertion_sort(int *a, size_t n);
void p1_selection_sort(int *a, size_t n);
void p1_merge_sort(int *a, size_t n);
void p1_quick_sort(int *a, size_t n);
void p1_heap_sort(int *a, size_t n);

/* 查找与边界 */
long p1_binary_search(const int *a, size_t n, int key);
long p1_lower_bound(const int *a, size_t n, int key);
long p1_upper_bound(const int *a, size_t n, int key);

/* 选择 */
int  p1_kth_smallest(const int *a, size_t n, size_t k);
void p1_top_k(const int *a, size_t n, int *out, size_t k);
size_t p1_merge_sorted(const int *a, size_t na, const int *b, size_t nb, int *out);

/* 去重 */
size_t p1_dedup_sorted(const int *a, size_t n, int *out);
size_t p1_dedup_hash(const int *a, size_t n, int *out);

/* 区间与统计 */
void   p1_partition(int *a, size_t n, int pivot, size_t *nless);
void   p1_rotate(int *a, size_t n, size_t k);
void   p1_shuffle(int *a, size_t n, unsigned seed);
size_t p1_sample_k(const int *a, size_t n, int *out, size_t k, unsigned seed);
size_t p1_count_inversions(const int *a, size_t n);
long   p1_range_sum(const int *a, size_t n, size_t from, size_t to);

#endif
