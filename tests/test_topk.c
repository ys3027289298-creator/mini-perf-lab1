#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "perf1_topk.h"

static int cmp_int_desc(const void *a, const void *b) {
    int x = *(const int *)a, y = *(const int *)b;
    return (x < y) - (x > y);   /* 降序 */
}

static unsigned rng_state;
static int rnd(void) {
    rng_state = rng_state * 1103515245u + 12345u;
    return (int)((rng_state >> 8) & 0x7fffffff) - 0x3fffffff;
}

static int fails = 0;

static void check_one(const int *a, size_t n, size_t k, const char *tag) {
    int *copy = (int *)malloc((n ? n : 1) * sizeof(int));
    int *ref = (int *)malloc((n ? n : 1) * sizeof(int));
    int *got = (int *)malloc(((k ? k : 1) + 1) * sizeof(int));
    memcpy(copy, a, n * sizeof(int));
    memcpy(ref, a, n * sizeof(int));

    size_t want_m = (k == 0 || n == 0) ? 0 : (n < k ? n : k);
    size_t got_m = p1_top_k_fast(a, n, got, k);

    /* 参考：完整排序（降序）后取前 want_m 个 */
    qsort(ref, n, sizeof(int), cmp_int_desc);

    if (got_m != want_m) {
        printf("[FAIL] %s: 返回个数 %zu，期望 %zu (n=%zu k=%zu)\n",
               tag, got_m, want_m, n, k);
        fails++;
    }
    if (memcmp(got, ref, want_m * sizeof(int)) != 0) {
        printf("[FAIL] %s: 结果与完整排序不一致 (n=%zu k=%zu)\n  got:", tag, n, k);
        for (size_t i = 0; i < got_m; i++) printf(" %d", got[i]);
        printf("\n  ref:");
        for (size_t i = 0; i < want_m; i++) printf(" %d", ref[i]);
        printf("\n");
        fails++;
    }
    /* 降序检查 */
    for (size_t i = 1; i < got_m; i++) {
        if (got[i - 1] < got[i]) {
            printf("[FAIL] %s: 输出非降序\n", tag);
            fails++;
            break;
        }
    }
    /* 原序不得被修改 */
    if (memcmp(copy, a, n * sizeof(int)) != 0) {
        printf("[FAIL] %s: 输入数组被修改\n", tag);
        fails++;
    }
    free(copy);
    free(ref);
    free(got);
}

int main(void) {
    setbuf(stdout, NULL);

    /* 边界：空输入 / k=0 */
    int dummy[1] = {0};
    int out[16];
    if (p1_top_k_fast(dummy, 0, out, 10) != 0) { printf("[FAIL] n=0\n"); fails++; }
    if (p1_top_k_fast(dummy, 1, out, 0) != 0) { printf("[FAIL] k=0\n"); fails++; }

    /* n == k（需求里的“只有十个元素”场景）：全部返回且降序 */
    {
        int ten[10];
        rng_state = 42;
        for (int i = 0; i < 10; i++) ten[i] = rnd();
        check_one(ten, 10, 10, "n==k==10");
    }

    /* n < k：返回全部，等价于整体降序排序 */
    {
        int few[3] = {5, -1, 5};
        check_one(few, 3, 10, "n<k");
    }

    /* 全相等、大量重复：多重集语义 */
    {
        int same[1000];
        for (int i = 0; i < 1000; i++) same[i] = 7;
        check_one(same, 1000, 10, "all-equal");
        int dup[20];
        for (int i = 0; i < 20; i++) dup[i] = (i * 3) % 4;   /* 只有 0..3 */
        check_one(dup, 20, 10, "heavy-dup");
    }

    /* 已升序 / 已降序 */
    {
        int asc[500], desc[500];
        for (int i = 0; i < 500; i++) { asc[i] = i - 250; desc[i] = 250 - i; }
        check_one(asc, 500, 10, "ascending");
        check_one(desc, 500, 10, "descending");
    }

    /* 随机化：多种规模、多种 k，固定种子可复现 */
    static int buf[20000];
    const size_t sizes[] = {1, 2, 3, 7, 10, 11, 31, 63, 100, 999, 4096, 20000};
    const size_t ks[] = {1, 2, 3, 5, 10, 11, 64};
    rng_state = 20261211;
    for (size_t s = 0; s < sizeof(sizes) / sizeof(sizes[0]); s++) {
        size_t n = sizes[s];
        for (int dist = 0; dist < 3; dist++) {
            for (size_t i = 0; i < n; i++) {
                if (dist == 0) buf[i] = rnd();                       /* 宽范围 */
                else if (dist == 1) buf[i] = rnd() % 17;             /* 窄范围多重复 */
                else buf[i] = (rnd() & 1) ? rnd() : -rnd();          /* 正负混杂 */
            }
            for (size_t j = 0; j < sizeof(ks) / sizeof(ks[0]); j++)
                check_one(buf, n, ks[j], "random");
        }
    }

    if (fails == 0) printf("test_topk: ALL PASS\n");
    return fails ? 1 : 0;
}
