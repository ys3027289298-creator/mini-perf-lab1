/* 并行归并的 C 侧核查：结果与串行实现逐元素一致。
 * 覆盖重复值、两段长度悬殊、刚好在并行下限两侧的规模。 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "p1_merge_fast.h"
#include "p1_merge_par.h"

static int fails = 0;
static unsigned long long st = 0x243f6a8885a308d3ULL;

static unsigned rnd(void) {
    st ^= st << 13;
    st ^= st >> 7;
    st ^= st << 17;
    return (unsigned)(st >> 16);
}

static int cmp_int(const void *x, const void *y) {
    int a = *(const int *)x, b = *(const int *)y;
    return (a > b) - (a < b);
}

static void try_case(size_t na, size_t nb, int spread, int threads) {
    size_t n = na + nb;
    int *a = (int *)malloc((na ? na : 1) * sizeof(int));
    int *b = (int *)malloc((nb ? nb : 1) * sizeof(int));
    int *ref = (int *)malloc((n ? n : 1) * sizeof(int));
    int *par = (int *)malloc((n ? n : 1) * sizeof(int));
    if (!a || !b || !ref || !par) { fails++; return; }
    for (size_t i = 0; i < na; i++) a[i] = (int)(rnd() % (unsigned)spread);
    for (size_t i = 0; i < nb; i++) b[i] = (int)(rnd() % (unsigned)spread);
    qsort(a, na, sizeof(int), cmp_int);
    qsort(b, nb, sizeof(int), cmp_int);

    p1_merge_pair(a, na, b, nb, ref);
    int did = p1_merge_pair_par(a, na, b, nb, par, threads);
    if (n < P1_MERGE_PAR_MIN) {
        /* 低于下限必须拒绝并行，交由调用方回退 */
        if (did != 0) { printf("na=%zu nb=%zu: 低于下限却返回并行\n", na, nb); fails++; }
        free(a); free(b); free(ref); free(par);
        return;
    }
    if (!did) { printf("na=%zu nb=%zu: 达到下限却未走并行\n", na, nb); fails++; }
    if (memcmp(ref, par, n * sizeof(int)) != 0) {
        printf("na=%zu nb=%zu spread=%d threads=%d: 并行结果与串行不一致\n",
               na, nb, spread, threads);
        fails++;
    }
    free(a); free(b); free(ref); free(par);
}

int main(void) {
    setbuf(stdout, NULL);
    const size_t M = P1_MERGE_PAR_MIN;
    for (int t = 2; t <= 8; t *= 2) {
        try_case(M / 2, M / 2, 5, t);
        try_case(M / 2, M / 2, 1000000, t);
        try_case(M / 2 - 1, M / 2, 1000000, t);       /* 刚好低于下限 */
        try_case(M / 2, M / 2 + 1, 1000000, t);       /* 刚好达到下限 */
        try_case(M, M, 5, t);
        try_case(M, M / 3, 1000000, t);
        try_case(M / 3, M, 1000000, t);
        try_case(M, 1, 1000000, t);
        try_case(1, M, 1000000, t);
        try_case(1, 0, 1000000, t);
    }
    /* 两段都空 */
    if (p1_merge_pair(NULL, 0, NULL, 0, NULL) != 0) { printf("空输入返回非 0\n"); fails++; }
    printf("merge par check fails=%d\n", fails);
    return fails ? 1 : 0;
}
