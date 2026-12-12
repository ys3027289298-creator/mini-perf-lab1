#ifndef KEYSORT_FAST_H
#define KEYSORT_FAST_H

#include <stddef.h>

/*
 * 按键排序记录的快内核（perf lab 1 的 p1_sort_by_key 所委托的实现）。
 *
 * 数据模型：keys[0..n) 与 vals[0..n) 一一配对。vals[i] 是第 i 条记录
 * 的内容/载荷（可以是原始下标、记录 id 或任意 int 字段）。排序后两条
 * 数组都按 keys 的升序就地重排，且同一条记录的 key 与 val 始终一起
 * 搬动——不会出现"字段已升序、内容却在重复键之间互相串位"。
 *
 * 题面五条契约：
 *   C1 排完之后 keys 非降（升序）；
 *   C2 每个位置上的 (key, val) 来自同一条原始记录（配对不乱）；
 *   C3 所有 key 相同时，记录保持原来的相对顺序（稳定）；
 *   C4 只有一个字段（n == 0 / 1，或记录本身只有一个 int 字段）也正确；
 *   C5 n = 21,000,000 时单次排序不超过 57 ms（见 bench/accept）。
 *
 * 算法：把每条记录打包成一个 64 位整数（高 32 位是翻转符号位后的 key，
 * 低 32 位是 val），任何搬动都以整条打包记录为单位。
 *   1. 并行扫描各段：按最高 11 位做直方图，同时求所有 key 的公共位
 *      (AND/OR) 与分段升序标志；
 *   2. 若所有 key 相同，或整表已经升序，立即原样返回（C3 / 零成本）；
 *   3. 依"最高变化位"自适应选择分桶窗口（最多 11 位、2048 桶），
 *      重复键集中在小值域时窗口会落到真正变化的高位，桶自然变小；
 *   4. 各线程用各自的直方图行 + 全局前缀和得到互不重叠的桶内落点，
 *      稳定分散打包记录到临时缓冲（段内保持原序 -> 桶稳定）；
 *   5. 桶间原子领桶、并行做桶内稳定 LSD 基数排序（剩余低位每趟 ≤11
 *      位，桶常驻 L2），最后一遍直接拆回 keys/vals。
 *
 * 线程只在规模 >= KS_MIN_PARALLEL 时启用；阶段之间用 join 汇合，
 * 不用易死锁的屏障。临时主缓冲按容量在进程内复用，避免每轮
 * 168 MB 的 mmap 缺页计入稳态计时。
 */

/* 按键升序就地排序配对数组。n == 0 / 1 或指针为空时直接返回。 */
void ks_sort_by_key(int *keys, int *vals, size_t n);

/*
 * 单字段记录排序：base 是 n 条定长记录（每条 rec_size 字节），
 * 按记录内偏移 key_off 处的 int 字段做稳定升序排序，整条记录一起搬。
 * rec_size == sizeof(int) 且 key_off == 0 即"记录只有一个字段"。
 * 成功返回 0；参数非法或内存不足返回 -1（此时不保证内容）。
 */
int ks_sort_records_int_field(void *base, size_t n,
                              size_t rec_size, size_t key_off);

/* 线程数覆盖：0 = 自动（在线 CPU 数，封顶 KS_DEFAULT_CAP）。
 * 传入值会被钳到 [1, KS_MAX_THREADS]。返回实际生效的覆盖值。 */
int ks_set_threads(int threads);
int ks_threads(void);

/* 内核名，供基准日志。 */
const char *ks_kernel_name(void);

#endif /* KEYSORT_FAST_H */
