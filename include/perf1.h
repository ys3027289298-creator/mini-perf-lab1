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

/* 批处理用的快分割：无分支单趟原地分割，O(n) 时间、O(1) 额外空间、函数内不分配。
 * 分割后 a[0, 返回) 全部 < pivot，a[返回, n) 全部 >= pivot；
 * 返回值为小于 pivot 的个数（与逐条判断 a[i] < pivot 的结果一致）。
 * pivot 取 INT_MIN 时所有元素都 >= pivot，返回值 0。 */
size_t p1_partition_fast(int *a, size_t n, int pivot);
/* 批量入口：对 parts 里的每一行原地分割，nless[i] 写回各行小于 pivot 的个数。
 * 一次跨语言调用处理整批，避免每行各过一次封送。 */
typedef struct {
    int   *data;    /* 行数据（原地修改） */
    size_t n;       /* 行长 */
    int    pivot;   /* 分割基准 */
} p1_part_row;
size_t p1_partition_rows(p1_part_row *rows, size_t nrows, size_t *nless);

void   p1_rotate(int *a, size_t n, size_t k);
void   p1_shuffle(int *a, size_t n, unsigned seed);
size_t p1_sample_k(const int *a, size_t n, int *out, size_t k, unsigned seed);
size_t p1_count_inversions(const int *a, size_t n);
long   p1_range_sum(const int *a, size_t n, size_t from, size_t to);


/* ---- 第二批：归并外排序与原地算法 ---- */
void p1_counting_sort(int *a, size_t n, int lo, int hi);
void p1_radix_sort(int *a, size_t n);
void p1_bucket_sort(int *a, size_t n, int nb, int lo, int hi);
void p1_shell_sort(int *a, size_t n);
void p1_cocktail_sort(int *a, size_t n);
void p1_comb_sort(int *a, size_t n);
void p1_gnome_sort(int *a, size_t n);
void p1_binary_insert_sort(int *a, size_t n);
void p1_pancake_sort(int *a, size_t n);
void p1_cycle_sort(int *a, size_t n);

/* ---- 第二批：区间与集合操作 ---- */
size_t p1_union_sorted(const int *a, size_t na, const int *b, size_t nb, int *out);
size_t p1_intersect_sorted(const int *a, size_t na, const int *b, size_t nb, int *out);
size_t p1_diff_sorted(const int *a, size_t na, const int *b, size_t nb, int *out);
size_t p1_symdiff_sorted(const int *a, size_t na, const int *b, size_t nb, int *out);
int    p1_is_subset(const int *a, size_t na, const int *b, size_t nb);

/* ---- 第二批：查找变体 ---- */
long p1_interpolation_search(const int *a, size_t n, int key);
long p1_exponential_search(const int *a, size_t n, int key);
long p1_ternary_search(const int *a, size_t n, int key);
long p1_first_ge(const int *a, size_t n, int key);
long p1_last_le(const int *a, size_t n, int key);
size_t p1_count_in_range(const int *a, size_t n, int lo, int hi);
long p1_find_peak(const int *a, size_t n);
long p1_find_rotation(const int *a, size_t n);
long p1_find_missing(const int *a, size_t n, int lo, int hi);

/* ---- 第二批：选择与排名 ---- */
int    p1_quickselect(int *a, size_t n, size_t k);
int    p1_median_of_medians(const int *a, size_t n);
size_t p1_nth_element(int *a, size_t n, size_t k);
void   p1_dutch_flag(int *a, size_t n, int pivot);
size_t p1_three_way(int *a, size_t n, int pivot, size_t *nless, size_t *nequal);

/* ---- 第二批：统计与序列 ---- */
int    p1_argmin(const int *a, size_t n);
int    p1_argmax(const int *a, size_t n);
size_t p1_longest_run(const int *a, size_t n, int *value);
size_t p1_lis_length(const int *a, size_t n);
size_t p1_longest_equal_run(const int *a, size_t n);
int    p1_next_permutation(int *a, size_t n);
int    p1_prev_permutation(int *a, size_t n);
int    p1_is_sorted(const int *a, size_t n);
size_t p1_stable_dedup(const int *a, size_t n, int *out);
size_t p1_move_zeroes(int *a, size_t n);
size_t p1_partition_parity(int *a, size_t n);
size_t p1_merge_inplace(int *a, size_t na, size_t nb);
size_t p1_merge_k(const int *a, size_t na, const int *b, size_t nb,
                  const int *c, size_t nc, int *out);
void   p1_sort_by_key(int *keys, int *vals, size_t n);
size_t p1_left_rotate(int *a, size_t n, size_t k);
size_t p1_right_rotate(int *a, size_t n, size_t k);

#endif
