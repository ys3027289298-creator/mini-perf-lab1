#ifndef ROTATE_FAST_H
#define ROTATE_FAST_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* =====================================================================
 * 左转（数组下标方向）快速内核
 *
 * 语义约定（与仓库里最笨的逐位搬移 p1_left_rotate 完全一致）：
 *   左转 k 位后，a[i] == 原 a[(i + k) mod n]
 *   等价于“每次把首元素搬到末尾，重复 k 次”。
 *
 * 边界约定（验收第 4、5、11 条）：
 *   n == 0            -> 直接返回 0，不动内存；
 *   k % n == 0        -> 转零位 / 转整圈，立即返回，不改变任何位置；
 *   k > n             -> 先按 n 取模，等价于 k % n。
 *
 * 所有原地内核均为 O(n) 时间、O(1) 额外空间，函数内不做任何堆分配，
 * 因此旋转路径的原生堆占用为 0（远低于“不超过输入一成”的上限）。
 * 返回值统一为规范化后的移位位数 k % n。
 * ===================================================================== */

/* 三次反转法：reverse[0,k) + reverse[k,n) + reverse[0,n)。
 * 访问模式连续、对缓存与向量化友好，适合作为通用实现。 */
size_t rot_left_reverse(int *a, size_t n, size_t k);

/* 环移法（gcd 环）：沿置换环每元素只搬一次，总赋值 n 次，
 * 内存流量约为三次反转的一半；循环内用加减代替取模。 */
size_t rot_left_cycle(int *a, size_t n, size_t k);

/* 默认快速内核：环移法（实测最快），与上面两个结果逐元素一致。 */
size_t rot_left_fast(int *a, size_t n, size_t k);

/* 右转：与左转对称，语义为 a[i] == 原 a[(i - k) mod n]。
 * 规范化后等价于左转 n - k（k%n==0 时为恒等）。 */
size_t rot_right_reverse(int *a, size_t n, size_t k);
size_t rot_right_cycle(int *a, size_t n, size_t k);
size_t rot_right_fast(int *a, size_t n, size_t k);

/* 非原地整批搬运：in 的前 n 个 int 旋转后写入 out（out 由调用方
 * 提供至少 n 个 int 的缓冲）。内部只有两次 memcpy 级整块搬运，
 * 不分配内存。供“list 进 list 出、整批两次封送”的便捷路径对照。 */
size_t rot_left_copy(const int *in, int *out, size_t n, size_t k);

/* 当前默认内核的算法标识，随每批落基准表，便于核对走的是哪条路径。 */
const char *rot_engine_name(void);

#ifdef __cplusplus
}
#endif

#endif /* ROTATE_FAST_H */
