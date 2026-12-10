#ifndef KTH_H
#define KTH_H

#include <stddef.h>
#include <stdint.h>

/*
 * perf lab 2 —— 第 K 小的高速选择路径。
 *
 * 与 perf1.c 里「拷贝整组 + 冒泡排序」的 p1_kth_smallest 不同，这里的实现：
 *   - 零堆分配：小秩走栈上有界堆扫描（至多 KTH_HEAP_CAP 个 int），
 *     其余走 O(n) 最坏情况的 MSB 基数窄化选择；
 *   - 就地工作（基数路径会重排缓冲内元素，值集合不变），不复制输入；
 *   - k 为 0-based 下标：k=0 即最小值，k=n-1 即最大值；
 *     题面「第十个 / 第十小」对应 k=10（与 p1_kth_smallest 的约定一致）。
 */

/* 栈上堆路径覆盖的最大秩窗口：min(k+1, n-k) <= KTH_HEAP_CAP 时走堆扫描。
 * k=10（第十小）窗口为 11，边界 k=0 / k=n-1 窗口为 1。 */
#define KTH_HEAP_CAP 64u

/*
 * 返回 a[0..n) 中第 k 小的值（等价于完整升序排序后的 a_sorted[k]）。
 * 非法参数（n==0 或 k>=n）返回 0；调用方应保证参数合法。
 * 不分配堆内存；函数可能就地重排 a。
 */
int p2_kth_select(int *a, size_t n, size_t k);

/* 与 p2_kth_select 相同，但承诺不修改 a（堆扫描路径本身只读；
 * 当秩窗口超出堆容量时内部仍调用就地基数路径，因此这里传入的缓冲
 * 必须可写——本接口保留给明确需要可变缓冲的调用方）。 */
int p2_kth_select_mut(int *a, size_t n, size_t k);

/*
 * 整批入口：一次调用处理 B 个批次，供 ctypes 整批封送。
 *
 *   data      ：所有批次首尾相接的 int32 负载，第 i 批位于
 *               data[off[i] .. off[i]+len[i])；
 *   total     ：data 中 int 的总数（用于越界校验）；
 *   off/len/k ：每批的偏移、长度、秩（长度均 >0，k < len）；
 *   B         ：批次数；
 *   out       ：调用方提供的 B 个 int，写入每批结果；
 *   ns_each   ：可选，调用方提供的 B 个 uint64，写入每批选择耗时（纳秒，
 *               CLOCK_MONOTONIC）；传 NULL 表示不计时。
 *
 * 返回 0 成功；负数为参数错误：
 *   -1 空指针；-2 B==0；-3 批次区间越界；-4 某批 n==0 或 k>=n。
 * 成功时每批选择自身不做任何堆分配。
 */
int p2_kth_batch(int *data, size_t total,
                 const size_t *off, const size_t *len, const size_t *k,
                 size_t B, int *out, uint64_t *ns_each);

/* 供验收/服务端读取的实现标识与容量常量。 */
const char *p2_kth_algo_name(void);
unsigned p2_kth_heap_cap(void);

#endif /* KTH_H */
