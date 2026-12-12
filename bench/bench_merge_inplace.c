/* p1_merge_inplace 性能基准：
 *   ./bench_merge_inplace <总元素数> [模式] [重复次数]
 * 模式 0=两段交错（最坏情况），1=完全不重叠，2=取值受限的随机两段。
 * 每次合并后与 qsort 的参照结果逐元素比对，并检查元素总数。 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "perf1.h"

static int cmp_int(const void *a, const void *b) {
    int x = *(const int *)a, y = *(const int *)b;
    return (x > y) - (x < y);
}

static unsigned s = 987654321u;
static unsigned rnd(void) { s = s * 1103515245u + 12345u; return s >> 16; }

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "usage: %s <n> [mode] [reps]\n", argv[0]); return 2; }
    size_t n = (size_t)strtoull(argv[1], NULL, 10);
    int mode = argc > 2 ? atoi(argv[2]) : 0;
    int reps = argc > 3 ? atoi(argv[3]) : 1;
    size_t na = n / 2, nb = n - na;

    int *a = malloc(n * sizeof(int));
    int *ref = malloc(n * sizeof(int));
    if (!a || !ref) { fprintf(stderr, "malloc 失败\n"); return 2; }

    for (int r = 0; r < reps; r++) {
        if (mode == 0) {
            for (size_t i = 0; i < na; i++) a[i] = (int)(2 * i);
            for (size_t i = 0; i < nb; i++) a[na + i] = (int)(2 * i + 1);
        } else if (mode == 1) {
            for (size_t i = 0; i < na; i++) a[i] = (int)i;
            for (size_t i = 0; i < nb; i++) a[na + i] = (int)(na + i);
        } else {
            for (size_t i = 0; i < na; i++) a[i] = (int)(rnd() % 1000003);
            qsort(a, na, sizeof(int), cmp_int);
            for (size_t i = 0; i < nb; i++) a[na + i] = (int)(rnd() % 1000003);
            qsort(a + na, nb, sizeof(int), cmp_int);
        }
        memcpy(ref, a, n * sizeof(int));
        qsort(ref, n, sizeof(int), cmp_int);

        struct timespec t0, t1;
        clock_gettime(CLOCK_MONOTONIC, &t0);
        size_t got = p1_merge_inplace(a, na, nb);
        clock_gettime(CLOCK_MONOTONIC, &t1);
        double ms = (t1.tv_sec - t0.tv_sec) * 1e3 + (t1.tv_nsec - t0.tv_nsec) / 1e6;

        int sorted = p1_is_sorted(a, n);
        int same = (got == n) && (memcmp(a, ref, n * sizeof(int)) == 0);
        printf("n=%zu mode=%d rep=%d  %.2f ms  sorted=%d multiset_ok=%d\n",
               n, mode, r, ms, sorted, same);
        if (!sorted || !same) return 1;
    }
    free(a);
    free(ref);
    return 0;
}
