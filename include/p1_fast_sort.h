#ifndef P1_FAST_SORT_H
#define P1_FAST_SORT_H
#include <stddef.h>

/*
 * 批处理排序卡（mini-perf-lab1 第二轮）的高速入口。
 *
 * 验收口径（见 bench/accept_sort.c、bench/accept_sort.py）：
 *   - n=2,000 整批两次批量封送（list <-> array('i')），单次排序中位数 <= 30 us；
 *   - n=1,000,000 单次排序中位数 <= 50 ms；
 *   - 四点 2,000 / 20,000 / 200,000 / 1,000,000 全部达标；
 *   - 结果与升序（qsort / Python sorted）逐元素相等，含负数、INT 边界、
 *     全相同、已有序、逆序、窄基数等分布；
 *   - 相对旧 p1_insertion_sort 加速比 >= 35 倍（n=2000 同口径）；
 *   - 排序内核自身 0 次堆分配、存活堆增量 0（malloc 插桩实测），
 *     额外工作区落在静态 BSS 或由调用方常驻提供，满足“堆占用 <= 输入一成”。
 *
 * 算法：LSD 基数排序 O(n)。低 3 字节按无符号字节序走 8bit x 4 趟；
 * 最高字节在分桶时直接 ^0x80 做有符号->无符号序映射（散布仍写原始位模式），
 * 因此不需要前后两遍全量符号翻转。大档（n>=65536）改用 16bit x 2 趟，
 * 趟数减半、顺序流量更小。n<=64 直接插入收尾。n 超过静态池容量时降级为
 * 零堆分配的原地 American-flag MSD 基数排序，任意规模结果仍正确。
 */

/* 规范入口：与 p1_insertion_sort 等基线同签名，drop-in 就地升序。
 * 工作区用文件内静态池（BSS，不是堆），跨批复用；函数内不调用堆函数。 */
void p1_fast_sort(int *a, size_t n);

/* 调用方提供 >= n 个 int 的常驻工作区版本；函数内同样 0 堆分配。
 * 结果留在 a 中（8bit/16bit 趟数均为偶数，末趟写回 a）。 */
void p1_sort_radix_buf(int *a, size_t n, int *buf);

/* 零额外工作区的原地 MSD American-flag 基数排序（仅 O(log n) 栈 + 插入收尾）。 */
void p1_sort_msd_inplace(int *a, size_t n);

/* 内核标识，落 SQLite 基准表 engine 列与 /health。 */
const char *p1_sort_engine_name(void);

#endif /* P1_FAST_SORT_H */
