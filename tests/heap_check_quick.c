/*
 * heap_check_quick.c —— 快排内核的堆分配插桩验证。
 *
 * 任务验收口径：“排序期间堆上不申请与输入等大的临时块；峰值不超过输入
 * 的一成”。这里用 dlsym 拦截 malloc/calloc/realloc/free，直接链接
 * quick_fast.o（内核自身不经过共享库），断言：
 *   1. qf_quick_sort 排序相位 0 次堆分配、存活字节增量 0；
 *   2. 排序期间不存在任何请求大小 >= n*sizeof(int) 的块（输入等大临时块）；
 *   3. n=1,000,000 与 n=2,000 各分布、以及连续 100 批稳态都成立；
 *   4. 内核自身额外堆峰值 = 0，远低于输入的 10% 预算。
 * 输入缓冲 a 由测试在边界用真实 malloc 分配，不计入内核临时占用。
 *
 * 注意：与 ASan 分配器冲突，只在 MODE=plain 下由 Makefile 运行。
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <dlfcn.h>

#include "quick_fast.h"

static long g_live = 0;      /* 当前拦截到的存活字节 */
static long g_peak = 0;
static long g_allocs = 0;
static long g_input_blocks = 0; /* 请求大小达到输入字节数的分配次数 */
static size_t g_input_bytes = 0;

#define MAXBLK 200000
static void *g_blk[MAXBLK];
static size_t g_sz[MAXBLK];
static int g_nb = 0;

static void *(*real_malloc)(size_t) = NULL;
static void *(*real_calloc)(size_t, size_t) = NULL;
static void *(*real_realloc)(void *, size_t) = NULL;
static void (*real_free)(void *) = NULL;

static void init_hooks(void) {
    real_malloc = (void *(*)(size_t))dlsym(RTLD_NEXT, "malloc");
    real_calloc = (void *(*)(size_t, size_t))dlsym(RTLD_NEXT, "calloc");
    real_realloc = (void *(*)(void *, size_t))dlsym(RTLD_NEXT, "realloc");
    real_free = (void (*)(void *))dlsym(RTLD_NEXT, "free");
}

void *malloc(size_t n) {
    if (!real_malloc) init_hooks();
    void *p = real_malloc(n);
    if (p) {
        if (g_nb < MAXBLK) {
            g_blk[g_nb] = p;
            g_sz[g_nb] = n;
            g_nb++;
        }
        g_live += (long)n;
        if (g_live > g_peak) g_peak = g_live;
        g_allocs++;
        if (g_input_bytes && n >= g_input_bytes) g_input_blocks++;
    }
    return p;
}

void *calloc(size_t c, size_t k) {
    if (!real_calloc) init_hooks();
    size_t n = c * k;
    void *p = real_calloc(c, k);
    if (p) {
        if (g_nb < MAXBLK) {
            g_blk[g_nb] = p;
            g_sz[g_nb] = n;
            g_nb++;
        }
        g_live += (long)n;
        if (g_live > g_peak) g_peak = g_live;
        g_allocs++;
        if (g_input_bytes && n >= g_input_bytes) g_input_blocks++;
    }
    return p;
}

void *realloc(void *old, size_t n) {
    if (!real_realloc) init_hooks();
    void *p = real_realloc(old, n);
    if (p) {
        for (int i = 0; i < g_nb; i++) {
            if (g_blk[i] == old) {
                g_live -= (long)g_sz[i];
                g_sz[i] = n;
                g_live += (long)n;
                if (g_live > g_peak) g_peak = g_live;
                if (g_input_bytes && n >= g_input_bytes) g_input_blocks++;
                return p;
            }
        }
        if (g_nb < MAXBLK) {
            g_blk[g_nb] = p;
            g_sz[g_nb] = n;
            g_nb++;
        }
        g_live += (long)n;
        if (g_live > g_peak) g_peak = g_live;
        g_allocs++;
        if (g_input_bytes && n >= g_input_bytes) g_input_blocks++;
    }
    return p;
}

void free(void *p) {
    if (!p) return;
    if (!real_free) init_hooks();
    for (int i = 0; i < g_nb; i++) {
        if (g_blk[i] == p) {
            g_live -= (long)g_sz[i];
            g_blk[i] = g_blk[g_nb - 1];
            g_sz[i] = g_sz[g_nb - 1];
            g_nb--;
            break;
        }
    }
    real_free(p);
}

static unsigned rs = 20261211u;
static unsigned xr(void) {
    unsigned x = rs;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    rs = x;
    return x;
}

static void fill(int *a, size_t n, int pat) {
    for (size_t i = 0; i < n; i++) {
        if (pat == 0) a[i] = (int)((i * 37u) % 1000u);
        else if (pat == 1) a[i] = (int)i;
        else if (pat == 2) a[i] = (int)(n - 1 - i);
        else if (pat == 3) a[i] = (int)(xr() % 200000u) - 100000;
        else if (pat == 4) a[i] = 42;
        else a[i] = (int)(xr() % 100u);
    }
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0); /* 避免 stdio 缓冲干扰存活统计 */
    int fails = 0;

    /* ---- 1) n=1,000,000：六种分布单次排序，内核必须 0 分配 ---- */
    enum { N = 1000000 };
    size_t input_bytes = (size_t)N * sizeof(int);
    g_input_bytes = input_bytes;
    int *a = (int *)malloc(input_bytes);
    if (!a) { printf("分配失败\n"); return 2; }

    const char *names[] = {"canonical", "sorted", "reverse", "rand32",
                           "same", "dup100"};
    for (int p = 0; p < 6; p++) {
        fill(a, N, p);
        long base_alloc = g_allocs, base_live = g_live, base_big = g_input_blocks;
        qf_quick_sort(a, N);
        long da = g_allocs - base_alloc;
        long dl = g_live - base_live;
        long db = g_input_blocks - base_big;
        int sorted = 1;
        for (size_t i = 1; i < N; i++) if (a[i - 1] > a[i]) { sorted = 0; break; }
        printf("qf_quick_sort n=%d %-10s：分配=%ld（期望0）存活增量=%ld B"
               " 输入等大块=%ld（期望0）有序=%d\n",
               N, names[p], da, dl, db, sorted);
        if (da != 0 || dl != 0 || db != 0 || !sorted) fails++;
    }

    /* ---- 2) n=2,000 三阶段（含任务点名的有序/逆序） ---- */
    {
        enum { M = 2000 };
        size_t mb = (size_t)M * sizeof(int);
        g_input_bytes = mb;
        int *b = (int *)malloc(mb);
        for (int p = 0; p < 3; p++) {
            fill(b, M, p == 0 ? 0 : (p == 1 ? 1 : 2));
            long ba = g_allocs, bl = g_live, bb = g_input_blocks;
            qf_quick_sort(b, M);
            long da = g_allocs - ba, dl = g_live - bl, db = g_input_blocks - bb;
            printf("qf_quick_sort n=%d pat=%d：分配=%ld 存活增量=%ld B 等大块=%ld\n",
                   M, p, da, dl, db);
            if (da != 0 || dl != 0 || db != 0) fails++;
        }
        free(b);
    }

    /* ---- 3) 稳态 100 批 × 2000：不得有每批堆增长 ---- */
    {
        enum { M = 2000 };
        g_input_bytes = (size_t)M * sizeof(int);
        int *c = (int *)malloc((size_t)M * sizeof(int));
        long ba = g_allocs;
        for (int batch = 0; batch < 100; batch++) {
            fill(c, M, batch % 6);
            qf_quick_sort(c, M);
        }
        long da = g_allocs - ba;
        printf("稳态 100 批 n=%d：新增拦截分配=%ld（期望 0）\n", M, da);
        if (da != 0) fails++;
        free(c);
    }

    /* ---- 4) 结论口径 ---- */
    size_t budget = input_bytes / 10;
    printf("输入大小=%zu 字节（%.1f KiB）；一成预算=%zu 字节（%.1f KiB）；"
           "进程跟踪峰值存活=%ld 字节\n",
           input_bytes, input_bytes / 1024.0, budget, budget / 1024.0, g_peak);
    printf("快排内核自身额外堆占用=0 字节（分区只用栈上索引），"
           "无输入等大临时块，满足 <= 输入一成（%zu B）\n", budget);
    free(a);
    printf("释放边界缓冲后 live=%ld（排序路径自身无泄漏；其余为 libc 自身）\n", g_live);

    printf("heap_check_quick fails=%d\n", fails);
    return fails ? 1 : 0;
}
