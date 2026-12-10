/* 堆占用验证：p1_partition_fast 原地分割，辅助堆占用必须是 0。
 *
 * 做法：把 malloc/calloc/realloc/free 全部插桩，记录存活字节与峰值；
 * 测试程序自己定义这些符号，动态链接的 libperf1.so 调用 malloc 时会
 * 经主程序的符号解析落到这里，库内分配也能抓到。
 * 构造期用 dlsym(RTLD_NEXT) 找到真正的 libc 实现；
 * 构造之前（dlsym 内部）的分配直通 __libc_*，不纳入统计。
 *
 * 编译（与 src/perf1.c 直接编进一个可执行文件，确保插桩生效）：
 *   gcc -D_GNU_SOURCE -O2 -Iinclude tests/heap_check.c src/perf1.c -ldl -o heap_check
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <dlfcn.h>
#include "perf1.h"

static long g_live = 0;
static long g_peak = 0;
static long g_allocs = 0;

#define MAXBLK 65536
static void *g_blk[MAXBLK];
static size_t g_sz[MAXBLK];
static int g_nb = 0;

static void *(*real_malloc)(size_t) = NULL;
static void *(*real_calloc)(size_t, size_t) = NULL;
static void *(*real_realloc)(void *, size_t) = NULL;
static void (*real_free)(void *) = NULL;

static int g_inited = 0;

/* dlsym 之前的重入分配走 libc 内部符号，避免死循环 */
extern void *__libc_malloc(size_t);
extern void *__libc_calloc(size_t, size_t);
extern void *__libc_realloc(void *, size_t);
extern void __libc_free(void *);

static void real_init(void) __attribute__((constructor));
static void real_init(void) {
    real_malloc = dlsym(RTLD_NEXT, "malloc");
    real_calloc = dlsym(RTLD_NEXT, "calloc");
    real_realloc = dlsym(RTLD_NEXT, "realloc");
    real_free = dlsym(RTLD_NEXT, "free");
    g_inited = 1;
}

static void track(void *p, size_t n) {
    if (!p || g_nb >= MAXBLK) return;
    g_blk[g_nb] = p;
    g_sz[g_nb] = n;
    g_nb++;
    g_live += (long)n;
    if (g_live > g_peak) g_peak = g_live;
    g_allocs++;
}

static void untrack(void *p) {
    if (!p) return;
    for (int i = 0; i < g_nb; i++) {
        if (g_blk[i] == p) {
            g_live -= (long)g_sz[i];
            g_blk[i] = g_blk[g_nb - 1];
            g_sz[i] = g_sz[g_nb - 1];
            g_nb--;
            return;
        }
    }
}

void *malloc(size_t n) {
    if (!g_inited) return __libc_malloc(n);
    void *p = real_malloc(n);
    track(p, n);
    return p;
}

void *calloc(size_t c, size_t k) {
    if (!g_inited) return __libc_calloc(c, k);
    void *p = real_calloc(c, k);
    track(p, c * k);
    return p;
}

void *realloc(void *old, size_t n) {
    if (!g_inited) return __libc_realloc(old, n);
    void *p = real_realloc(old, n);
    if (p) {
        untrack(old);
        track(p, n);
    }
    return p;
}

void free(void *p) {
    if (!g_inited) { __libc_free(p); return; }
    untrack(p);
    real_free(p);
}

int main(void) {
    /* 先用静态缓冲接管 stdout，之后的 printf 不再向堆要 4 KiB 缓冲；
     * 再拍一次基线，最后的存活量应回到基线（只多出我们主动分配并已释放的块）。 */
    static char outbuf[8192];
    setvbuf(stdout, outbuf, _IOFBF, sizeof outbuf);
    printf("堆插桩：p1_partition_fast 原地分割不分配。\n");

    const size_t sizes[] = {2000, 4000, 1000000};
    int fails = 0;

    for (size_t s = 0; s < sizeof(sizes) / sizeof(sizes[0]); s++) {
        size_t n = sizes[s];
        int *a = malloc(n * sizeof(int));
        for (size_t i = 0; i < n; i++)
            a[i] = (int)((uint32_t)(i * 2654435761u) - 1000001u);

        long base_alloc = g_allocs, base_live = g_live, base_peak = g_peak;
        size_t nless = p1_partition_fast(a, n, 0);
        long allocs = g_allocs - base_alloc;
        long live = g_live - base_live;
        long peak = g_peak - base_peak;

        /* 后置条件：左半 < 0，右半 >= 0，计数与逐元素判断一致 */
        size_t count = 0, bad = 0;
        for (size_t i = 0; i < n; i++) {
            count += (a[i] < 0);
            if (i < nless && a[i] >= 0) bad++;
            if (i >= nless && a[i] < 0) bad++;
        }
        int ok = (nless == count && bad == 0);
#ifndef __SANITIZE_ADDRESS__
        /* 零分配断言只对纯净构建成立（ASan 首次插桩会一次性记账） */
        ok = ok && allocs == 0 && live == 0;
#endif
        if (!ok) fails++;
        printf("n=%-8zu 分割：malloc 次数=%ld（期望 0），净增存活=%ld 字节（期望 0），"
               "峰值增=%ld 字节；nless=%zu 逐元素计数=%zu，违例=%zu  %s\n",
               n, allocs, live, peak, nless, count, bad, ok ? "✓" : "✗");
        free(a);
    }

#ifndef __SANITIZE_ADDRESS__
    /* 多行批量入口只在纯净构建里做"零分配"断言：
     * ASan 在首次进入被插桩代码时会为栈帧/影子内存记账，造成一次性分配。 */
    {
        size_t n = 2000, m = 8;
        p1_part_row rows[8];
        size_t nless[8];
        int *bufs[8];
        for (size_t r = 0; r < m; r++) {
            bufs[r] = malloc(n * sizeof(int));
            for (size_t i = 0; i < n; i++) bufs[r][i] = (int)(i * 37 + r * 101) - 1000;
            rows[r].data = bufs[r];
            rows[r].n = n;
            rows[r].pivot = 0;
        }
        long base_alloc = g_allocs;
        size_t total = p1_partition_rows(rows, m, nless);
        long allocs = g_allocs - base_alloc;
        size_t chk = 0;
        for (size_t r = 0; r < m; r++) {
            chk += nless[r];
            for (size_t i = 0; i < nless[r]; i++) if (bufs[r][i] >= 0) { fails++; break; }
        }
        int ok = (allocs == 0 && total == chk);
        if (!ok) fails++;
        printf("批量 8 行：malloc 次数=%ld（期望 0），nless 总和 %zu；%s\n",
               allocs, total, ok ? "✓" : "✗");
        for (size_t r = 0; r < m; r++) free(bufs[r]);
    }
#endif

    long end_live = g_live;
#ifndef __SANITIZE_ADDRESS__
    /* ASan 运行期会持有少量自身的内存管理块，live==0 只在纯净构建里断言 */
    printf("结束后 live=%ld 字节（期望 0，即无泄漏）\n", end_live);
    if (end_live != 0) fails++;
#else
    printf("结束后 live=%ld 字节（ASan 构建：其运行期自身会持有少量块，不作断言）\n",
           end_live);
#endif
    printf("fails=%d\n", fails);
    return fails ? 1 : 0;
}
