#ifndef P1_FAST_H
#define P1_FAST_H
#include <stddef.h>

/*
 * perf lab 2：五条硬指标对应的高速排序入口。
 *
 * 设计要点（见 src/p1_fast.c 与 bench/accept.c 的实测）：
 *   - 算法：LSD 基数排序，base 256、固定 4 趟，顺序计数 + 顺序散布，
 *     线性 O(n)，无比较器、无 O(n log n) 分支误判；
 *   - 内存：排序例程自身不调用任何堆分配函数。题设两档（4100 / 380000）
 *     走编译期静态复用工作区（BSS，不是堆）；n 超过静态容量时降级为
 *     零堆分配的原地 MSD American-flag 基数排序，任意规模结果仍正确；
 *   - 符号：最高字节按 ^0x80 分桶，有符号 int 的升序与无符号桶序一致；
 *   - 结果：就地排成升序，与 qsort / Python sorted 逐元素相等。
 */

/* 规范入口：与 p1_bubble_sort 等六个基线同签名，可直接放进排序函数表。
 * 对调用方而言就是“把 int 数组就地排成升序”。 */
void p1_fast_sort(int *a, size_t n);

/* 显式工作区版本：buf 必须至少容纳 n 个 int，由调用方常驻提供、跨批复用；
 * 函数内 0 次堆分配。结果留在 a 中（4 趟为偶数，末趟即写回 a）。
 * 适合服务端批处理主路径：工作区与输入缓冲一样由外层持有。 */
void p1_radix_sort_buf(int *a, size_t n, int *buf);

/* 零堆分配的原地 MSD 基数排序（American-flag），仅用 O(log n) 栈；
 * 作为超大 n 的降级路径，也可在不允许任何静态工作区时单独使用。 */
void p1_msd_radix_inplace(int *a, size_t n);

#endif /* P1_FAST_H */
