/* 定义 P1_MALLOC_TRAP 后启用 calloc 拦截：trap_on 打开时 calloc 一律失败，
 * 用来验证小 k 路径不依赖堆分配（堆占用约束）。 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "perf1.h"

#ifdef P1_MALLOC_TRAP
static int trap_on = 0;
/* 不用 __libc_calloc：ASan 下它绕过拦截器簿记，配对 free 会报 wild pointer。
 * 基于同样被 ASan 拦截的 malloc + memset 自己实现，行为与 calloc 一致。 */
void *calloc(size_t nmemb, size_t sz) {
    if (trap_on) return NULL;
    void *p = malloc(nmemb * sz);
    if (p) memset(p, 0, nmemb * sz);
    return p;
}
#endif

static int fails = 0;

static void check(int cond, const char *msg) {
    if (!cond) { printf("FAIL: %s\n", msg); fails++; }
}

/* 元素是否都在原数组里（原数组值互不相同，直接按值比对即可） */
static int all_members(const int *a, size_t n, const int *out, size_t k) {
    for (size_t i = 0; i < k; i++) {
        int found = 0;
        for (size_t j = 0; j < n; j++) if (a[j] == out[i]) { found = 1; break; }
        if (!found) return 0;
    }
    return 1;
}

static int all_distinct(const int *out, size_t k) {
    for (size_t i = 0; i < k; i++)
        for (size_t j = i + 1; j < k; j++)
            if (out[i] == out[j]) return 0;
    return 1;
}

int main(void) {
    setbuf(stdout, NULL);

    /* 1..n 互不相同的数据，成员/去重检查才严格 */
    enum { N = 2000 };
    int a[N], out[N];
    for (int i = 0; i < N; i++) a[i] = i + 1;

    /* 1) 同种子两次结果完全相同 */
    size_t m1 = p1_sample_k(a, N, out, 10, 12345u);
    int first[10];
    memcpy(first, out, sizeof first);
    memset(out, 0, sizeof out);
    size_t m2 = p1_sample_k(a, N, out, 10, 12345u);
    check(m1 == 10 && m2 == 10, "返回值应为 k=10");
    check(memcmp(first, out, sizeof first) == 0, "同种子两次结果必须相同");

    /* 2) 不同种子结果不同（极小概率巧合，换若干种子重试） */
    int differ = 0;
    for (unsigned s = 1; s < 20 && !differ; s++) {
        int other[10];
        p1_sample_k(a, N, other, 10, s);
        if (memcmp(first, other, sizeof first) != 0) differ = 1;
    }
    check(differ, "不同种子结果应不同");

    /* 3) 无放回：10 个互不相同且都在原数据里 */
    check(all_distinct(out, 10), "小 k 路径：结果必须互不相同");
    check(all_members(a, N, out, 10), "小 k 路径：结果必须都在原数据里");

    /* 4) 边界：k == n 必须给出全部元素（位图分支） */
    size_t mk = p1_sample_k(a, N, out, N, 777u);
    check(mk == N, "k==n 返回 n");
    check(all_distinct(out, N), "k==n 必须互不相同（即全排列）");
    check(all_members(a, N, out, N), "k==n 必须覆盖全部原元素");

    /* 5) 大 k 位图分支（阈值 P1_SAMPLE_SMALL_K=32 以上） */
    size_t kb = 100;
    size_t mb = p1_sample_k(a, N, out, kb, 999u);
    check(mb == kb, "大 k 返回值");
    check(all_distinct(out, kb), "大 k 路径：互不相同");
    check(all_members(a, N, out, kb), "大 k 路径：成员关系");

    /* 6) k > n 收敛为 n；n 或 k 为 0 不崩 */
    check(p1_sample_k(a, N, out, N + 50, 1u) == N, "k>n 应收敛为 n");
    check(p1_sample_k(a, N, out, 0, 1u) == 0, "k=0 返回 0");
    check(p1_sample_k(a, 0, out, 5, 1u) == 0, "n=0 返回 0");

    /* 7) 小 k 路径不依赖堆：calloc 被拦截后 k=10 仍应正常出结果 */
#ifdef P1_MALLOC_TRAP
    trap_on = 1;
    int trap_out[10];
    size_t mt = p1_sample_k(a, N, trap_out, 10, 42u);
    check(mt == 10, "小 k 路径在 calloc 失败时仍须工作（零堆分配）");
    check(all_distinct(trap_out, 10) && all_members(a, N, trap_out, 10),
          "拦截分配后结果仍须正确");
    /* 大 k 路径在 calloc 失败时返回 0 而不是崩 */
    check(p1_sample_k(a, N, out, 100, 42u) == 0, "大 k 分配失败应返回 0");
    trap_on = 0;
#endif

    /* 8) 批量入口：一次调用多批，顺序紧凑，各自确定性成立 */
    struct p1_sample_spec spec[4] = {
        {11u, 10}, {22u, 5}, {11u, 10}, {33u, 200},
    };
    int bout[10 + 5 + 10 + 200];
    long total = p1_sample_batches(a, N, spec, 4, bout);
    check(total == 225, "批量返回总元素数");
    check(memcmp(bout, bout + 15, 10 * sizeof(int)) == 0,
          "批量内同 seed 的两批结果必须相同");
    check(all_distinct(bout + 15 + 10, 200), "批量内大 k 批互不相同");
    check(all_members(a, N, bout + 15 + 10, 200), "批量内大 k 批成员关系");
    check(p1_sample_batches(a, N, spec, 0, bout) == 0, "空批量返回 0");
    struct p1_sample_spec bad[1] = {{1u, N + 1}};
    check(p1_sample_batches(a, N, bad, 1, bout) == -1, "k>n 批量应返回 -1");
    check(p1_sample_batches(NULL, N, spec, 1, bout) == -1, "空数组批量应返回 -1");

    if (fails == 0) printf("sample tests: all ok\n");
    return fails ? 1 : 0;
}
