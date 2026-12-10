#ifndef P1_RS_H
#define P1_RS_H

/*
 * 区间和专题（perf lab · range-sum）
 * =================================
 * 旧基线 p1_range_sum（src/perf1.c）对每个区间逐元素累加，代价 O(区间长度)；
 * 经 ctypes 逐条调用时，一万个区间就是一万次 FFI 封送，实测八成时间花在
 * 封送上。本模块用前缀和把单次查询降到 O(1)：
 *
 *     pref[0] = 0
 *     pref[i+1] = pref[i] + a[i]      （int64 顺序累加，与逐项相加同序列）
 *     sum(a[lo..hi)) = pref[hi] - pref[lo]
 *
 * 输入元素是仓库一贯的有符号 32 位 int；n <= 1e8 时任意区间和绝对值
 * <= 1e8 * 2^31 ≈ 2.15e17 < 2^63，int64 前缀严格不溢出，因此结果与
 * Python 逐项相加 / 朴素 long 累加完全一致（整数结合律，无舍入）。
 *
 * 封送形态（见 python/range_sum.py 与 acceptance/）：
 *   1) p1_rs_build  —— 原始数组进 C 一次，建好的前缀表常驻原生堆，
 *                      对应服务端“数据集加载/统计路径初始化”；
 *   2) p1_rs_batch  —— 一万个区间的端点数组进 C、结果数组在同一次调用里
 *                      写出，整批只过这一次 FFI。
 * 从原始数组算起的整批流程一共恰好两次 FFI 进入。
 */

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* 不透明前缀表：句柄与前缀数组在同一次 malloc 里（仅 1 次堆分配）。 */
typedef struct p1_rs_table p1_rs_table;

/* 建表。a 可为 NULL 当且仅当 n == 0。成功返回表指针，失败返回 NULL。
 * 建表后表不持有 a 的指针，调用方可立即释放或改写 a。 */
p1_rs_table *p1_rs_build(const int *a, size_t n);

/* 释放表（NULL 安全）。 */
void p1_rs_free(p1_rs_table *t);

/* 表覆盖的元素个数。 */
size_t p1_rs_n(const p1_rs_table *t);

/* 引擎逻辑堆占用字节 = sizeof(句柄) + (n+1)*sizeof(int64_t)。 */
size_t p1_rs_bytes(const p1_rs_table *t);

/* 单次区间和，半开区间 [lo, hi)。
 * 空区间 lo == hi 自然得到 0；lo > hi、hi > n、空表等非法情形也一律返回 0，
 * 与旧 p1_range_sum 的拒绝口径一致（旧实现对 from>=to / to>n 均返回 0）。 */
int64_t p1_rs_query(const p1_rs_table *t, size_t lo, size_t hi);

/* 整批查询：k 个区间，端点分别在 lo[0..k) / hi[0..k)，结果写 out[0..k)。
 * 一次 C 调用处理整批；逐区间做合法性兜底（非法 -> 0）。返回 k。
 * out 与端点数组不得重叠。 */
size_t p1_rs_batch(const p1_rs_table *t,
                   const size_t *lo, const size_t *hi,
                   size_t k, int64_t *out);

/* 朴素顺序累加参考（O(hi-lo)，与 p1_range_sum 同语义），供测试对拍。
 * 调用方保证 0 <= lo <= hi <= n；a 非空（hi 可以等于 0）。 */
int64_t p1_rs_ref_sum(const int *a, size_t lo, size_t hi);

/* 无句柄热路径直查：pref 是长度 n+1 的前缀表且端点合法。
 * 10ns 闸门压的就是这条“两次 64 位读 + 一条减”的指令序列；
 * static inline 让基准/服务热路径直接内联，没有函数调用开销。 */
static inline int64_t p1_rs_pref_sum(const int64_t *pref, size_t lo, size_t hi) {
    return pref[hi] - pref[lo];
}

#ifdef __cplusplus
}
#endif

#endif /* P1_RS_H */
