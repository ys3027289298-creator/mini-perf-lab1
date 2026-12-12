#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "perf1.h"

/* 对拍口径：两种实现都必须指向数组最小值。
   重复最小值时下标可能有多个合法解（旋转位数本身已不可区分），
   此时只要求返回值落在最小值位置上；无重复时要求与线性扫描完全一致。 */

static int min_at(const int *a, size_t n, long idx) {
    if (idx < 0 || (size_t)idx >= n) return 0;
    int m = a[0];
    for (size_t i = 1; i < n; i++) if (a[i] < m) m = a[i];
    return a[idx] == m;
}

static int has_dup(const int *a, size_t n) {
    for (size_t i = 1; i < n; i++) if (a[i] == a[i - 1]) return 1;
    return 0;
}

static int check(const char *tag, const int *a, size_t n) {
    long fast = p1_find_rotation(a, n);
    long naive = p1_find_rotation_naive(a, n);
    int ok_min = min_at(a, n, fast);
    int sorted = 1;
    for (size_t i = 1; i < n; i++) if (a[i - 1] > a[i]) { sorted = 0; break; }

    if (!ok_min) {
        printf("[%s] FAIL: 返回 %ld 不是最小值位置 (naive=%ld)\n", tag, fast, naive);
        return 1;
    }
    /* 无重复或数组本就有序时，答案唯一，必须与基线逐位相同 */
    if ((!has_dup(a, n) || sorted) && fast != naive) {
        printf("[%s] FAIL: fast=%ld naive=%ld，答案本应唯一\n", tag, fast, naive);
        return 1;
    }
    return 0;
}

/* 把 base 右移 k 位后检查全部 k */
static int check_all_rotations(const char *tag, const int *base, size_t n) {
    int *work = malloc(n * sizeof(int));
    if (!work) { printf("oom\n"); return 1; }
    int fails = 0;
    for (size_t k = 0; k < n; k++) {
        for (size_t i = 0; i < n; i++) work[i] = base[(i + n - k) % n];
        char sub[64];
        snprintf(sub, sizeof sub, "%s/k=%zu", tag, k);
        fails += check(sub, work, n);
    }
    free(work);
    return fails;
}

int main(void) {
    int fails = 0;

    /* ---- 题面固定场景 ---- */
    {
        /* 1) 转一位报一、转七位也报一的典型坏二分现场：无重复 16 元素 */
        int base[16];
        for (int i = 0; i < 16; i++) base[i] = i;
        int work[16];
        for (int k = 0; k < 16; k++) {
            for (int i = 0; i < 16; i++) work[i] = base[(i + 16 - k) % 16];
            long got = p1_find_rotation(work, 16);
            if (got != k) {
                printf("[题面/无重复 k=%d] FAIL: got=%ld\n", k, got);
                fails++;
            }
        }
        /* 半圈：转 8 位必须报 8，不能像坏二分那样报 0 */
        for (int i = 0; i < 16; i++) work[i] = base[(i + 16 - 8) % 16];
        long half = p1_find_rotation(work, 16);
        if (half != 8) { printf("[题面/半圈] FAIL: got=%ld expect 8\n", half); fails++; }
        else printf("题面无重复 16 元素：k=1..15 全部命中，半圈=%ld\n", half);

        /* 2) 没转报 0；转 n-1 位报 n-1 */
        if (p1_find_rotation(base, 16) != 0) { printf("[没转] FAIL\n"); fails++; }
        for (int i = 0; i < 16; i++) work[i] = base[(i + 1) % 16]; /* 右移 15 位 */
        if (p1_find_rotation(work, 16) != 15) { printf("[转 n-1] FAIL: got=%ld\n", p1_find_rotation(work, 16)); fails++; }
    }

    /* ---- 边界：0 / 1 / 2 元素 ---- */
    {
        int one[1] = {42};
        if (p1_find_rotation(NULL, 0) != 0) { printf("[空数组] FAIL\n"); fails++; }
        if (p1_find_rotation(one, 1) != 0) { printf("[单元素] FAIL\n"); fails++; }
        int two0[2] = {1, 2}, two1[2] = {2, 1};
        if (p1_find_rotation(two0, 2) != 0) { printf("[两元素有序] FAIL\n"); fails++; }
        if (p1_find_rotation(two1, 2) != 1) { printf("[两元素转1] FAIL\n"); fails++; }
    }

    /* ---- 原测试里的例子 ---- */
    {
        int rt[5] = {4, 5, 1, 2, 3};
        long r = p1_find_rotation(rt, 5);
        if (r != 2) { printf("[原用例 {4,5,1,2,3}] FAIL: got=%ld expect 2\n", r); fails++; }
    }

    /* ---- 无重复：多种规模穷举所有旋转位 ---- */
    {
        size_t sizes[] = {2, 3, 4, 5, 7, 8, 15, 16, 17, 31, 32, 33, 63, 64, 65, 127, 128, 257};
        for (size_t s = 0; s < sizeof(sizes) / sizeof(sizes[0]); s++) {
            size_t n = sizes[s];
            int *base = malloc(n * sizeof(int));
            if (!base) return 2;
            for (size_t i = 0; i < n; i++) base[i] = (int)i * 3 - 7;
            char tag[64];
            snprintf(tag, sizeof tag, "distinct n=%zu", n);
            fails += check_all_rotations(tag, base, n);
            free(base);
        }
    }

    /* ---- 重复值：构造多组非降序列，穷举旋转，与基线对拍 ---- */
    {
        /* 块状重复 + 跨旋转点重复的最小值 */
        int b1[8] = {1, 1, 2, 3, 5, 8, 13, 13};
        fails += check_all_rotations("dup-blocks", b1, 8);

        int b2[6] = {1, 1, 1, 2, 3, 3};
        fails += check_all_rotations("dup-min-wrap", b2, 6);

        /* 全相等：任何旋转结果都一样，唯一合法答案是 0（naive 也是 0） */
        int b3[10];
        for (int i = 0; i < 10; i++) b3[i] = 7;
        for (size_t k = 0; k < 10; k++) {
            int work[10];
            for (int i = 0; i < 10; i++) work[i] = b3[(i + 10 - k) % 10];
            long r = p1_find_rotation(work, 10);
            if (r != 0) { printf("[全相等 k=%zu] FAIL: got=%ld\n", k, r); fails++; }
        }

        /* 题面点名：序列里有重复值时结果仍正确 */
        int b4[9] = {1, 2, 2, 3, 4, 5, 5, 6, 7};
        fails += check_all_rotations("dup-puzzle", b4, 9);

        /* 陷阱：最小值同时出现在两端，a[0] <= a[n-1] 但数组并不有序，
           "首元素 <= 尾元素就返回 0"的伪快路径会在这里答错 */
        int t5[4] = {1, 2, 3, 1};
        long r5 = p1_find_rotation(t5, 4);
        if (!min_at(t5, 4, r5)) { printf("[首尾同最小值 {1,2,3,1}] FAIL: got=%ld\n", r5); fails++; }
        int t6[6] = {1, 1, 2, 4, 1, 1};
        long r6 = p1_find_rotation(t6, 6);
        if (!min_at(t6, 6, r6)) { printf("[首尾同最小值 {1,1,2,4,1,1}] FAIL: got=%ld\n", r6); fails++; }
        else printf("首尾同最小值陷阱：{1,2,3,1}->%ld {1,1,2,4,1,1}->%ld（均落在最小值位）\n", r5, r6);
    }

    /* ---- 随机对拍：随机非降序列 + 随机旋转 ---- */
    {
        srand(20261212u);
        int iters = 20000;
        for (int t = 0; t < iters; t++) {
            size_t n = (size_t)(1 + rand() % 200);
            int *base = malloc(n * sizeof(int));
            int *work = malloc(n * sizeof(int));
            if (!base || !work) return 2;
            /* 随机非降序列：值域故意压小以制造大量重复 */
            int v = 0;
            for (size_t i = 0; i < n; i++) { v += rand() % 4; base[i] = v; }
            size_t k = (size_t)rand() % n;
            for (size_t i = 0; i < n; i++) work[i] = base[(i + n - k) % n];

            long fast = p1_find_rotation(work, n);
            long naive = p1_find_rotation_naive(work, n);
            if (!min_at(work, n, fast)) {
                printf("[随机 #%d n=%zu k=%zu] FAIL: fast=%ld 不是最小值位置\n", t, n, k, fast);
                fails++;
            }
            if (!has_dup(work, n) && fast != naive) {
                printf("[随机 #%d n=%zu k=%zu] FAIL: 无重复却不一致 fast=%ld naive=%ld\n",
                       t, n, k, fast, naive);
                fails++;
            }
            free(base);
            free(work);
        }
        printf("随机对拍 %d 组完成\n", iters);
    }

    if (fails == 0)
        printf("ALL PASS: 报数即最小值 / 没转=0 / 转n-1=n-1 / 重复值 / 与基线对拍\n");
    else
        printf("fails=%d\n", fails);
    return fails ? 1 : 0;
}
