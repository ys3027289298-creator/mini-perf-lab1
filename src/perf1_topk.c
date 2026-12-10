#include "perf1_topk.h"

/*
 * 有界小顶堆求 Top-K：
 *   - 堆里始终保留目前见过的最大 k 个值，堆顶是其中最小者；
 *   - 新值仅在严格大于堆顶时才替换堆顶并下沉，等于不换——
 *     因此重复值按多重集保留，结果与完整排序取前 k 完全一致；
 *   - 输入只读（const），全程不拷贝、不重排原数组；
 *   - 辅助空间固定为 k 个 int（调用方提供的 out 之外无任何分配）。
 */

static void sift_down(int *h, size_t n, size_t i) {
    int v = h[i];
    for (;;) {
        size_t c = 2 * i + 1;
        if (c >= n) break;
        if (c + 1 < n && h[c + 1] < h[c]) c++;   /* 取较小的孩子 */
        if (h[c] >= v) break;
        h[i] = h[c];
        i = c;
    }
    h[i] = v;
}

size_t p1_top_k_fast(const int *a, size_t n, int *out, size_t k) {
    if (k == 0 || n == 0) return 0;

    size_t m = n < k ? n : k;                    /* n < k：返回全部 */

    /* 1. 前 m 个元素直接填满堆（线性建堆） */
    for (size_t i = 0; i < m; i++) out[i] = a[i];
    for (size_t i = m / 2; i > 0; i--) sift_down(out, m, i - 1);

    /* 2. 其余元素与堆顶比较，只在更优时入堆 */
    if (m == k) {
        for (size_t i = m; i < n; i++) {
            if (a[i] > out[0]) {
                out[0] = a[i];
                sift_down(out, m, 0);
            }
        }
    }

    /* 3. 堆内是目标集合，按降序逐个取出：交换堆顶与末尾，缩小堆后修复 */
    for (size_t end = m; end > 1; end--) {
        int t = out[0];
        out[0] = out[end - 1];
        out[end - 1] = t;
        sift_down(out, end - 1, 0);
    }
    return m;
}
