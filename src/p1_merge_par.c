#include "p1_merge_par.h"
#include "p1_merge_fast.h"
#include <string.h>
#include <pthread.h>

#define P1_MERGE_PAR_MAX 8

typedef struct {
    const int *a, *b;
    int *out;
    size_t ai, ae, bj, be, k;
} merge_job;

static void run_job(merge_job *j) {
    const int *a = j->a + j->ai, *b = j->b + j->bj;
    int *out = j->out + j->k;
    size_t na = j->ae - j->ai, nb = j->be - j->bj;
    size_t i = 0, jj = 0, k = 0;
    while (i < na && jj < nb) {
        int x = a[i], y = b[jj];
        size_t t = (size_t)(x <= y);
        out[k++] = t ? x : y;
        i += t;
        jj += t ^ 1;
    }
    if (i < na) memcpy(out + k, a + i, (na - i) * sizeof(int));
    if (jj < nb) memcpy(out + k, b + jj, (nb - jj) * sizeof(int));
}

static void *run_job_thread(void *arg) {
    run_job((merge_job *)arg);
    return NULL;
}

int p1_merge_pair_par(const int *a, size_t na,
                      const int *b, size_t nb,
                      int *out, int threads) {
    size_t n = na + nb;
    if (threads <= 1 || n < P1_MERGE_PAR_MIN) return 0;
    if (threads > P1_MERGE_PAR_MAX) threads = P1_MERGE_PAR_MAX;

    /* 先按名次切出各段边界。名次与切分点的对应关系决定了各段范围，
     * 因此每段结果的位置也与串行合并完全一致。 */
    size_t m[P1_MERGE_PAR_MAX + 1], ai[P1_MERGE_PAR_MAX + 1],
           bj[P1_MERGE_PAR_MAX + 1];
    m[0] = 0;
    ai[0] = 0;
    bj[0] = 0;
    for (int c = 1; c <= threads; c++) {
        size_t mm = n * (size_t)c / (size_t)threads;
        m[c] = mm;
        ai[c] = p1_merge_split_rank(a, na, b, nb, mm);
        bj[c] = mm - ai[c];
    }

    merge_job jobs[P1_MERGE_PAR_MAX];
    pthread_t tid[P1_MERGE_PAR_MAX];
    int started[P1_MERGE_PAR_MAX] = {0};
    for (int c = 0; c < threads; c++) {
        jobs[c].a = a; jobs[c].b = b; jobs[c].out = out;
        jobs[c].ai = ai[c]; jobs[c].ae = ai[c + 1];
        jobs[c].bj = bj[c]; jobs[c].be = bj[c + 1];
        jobs[c].k = m[c];
        if (pthread_create(&tid[c], NULL, run_job_thread, &jobs[c]) != 0) {
            /* 线程起不来就在本线程跑掉，结果不变 */
            run_job(&jobs[c]);
            started[c] = 0;
        } else {
            started[c] = 1;
        }
    }
    for (int c = 0; c < threads; c++)
        if (started[c]) pthread_join(tid[c], NULL);
    return 1;
}
