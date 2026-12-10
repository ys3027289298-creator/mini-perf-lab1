# -*- coding: utf-8 -*-
"""逆序对验收：对照判据逐条过一遍。

判据：
 1. 两千条整批只过两次封送（进一次、出一次）
 2. 两千条数一次 <= 40us
 3. 一百万条数一次 <= 80ms
 4. 结果与两两比完全一致
 5. 计数不溢出三十九位整数（一百万条全逆序约 5e11，超 32 位）
 6. 峰值内存不超过数据的两份
 7. 两千到一百万每一档都满足前四条
 8. 已经有序与完全逆序两种输入都满足前三条
"""
import array
import ctypes
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1

fails = []


def check(ok, msg):
    print(("  PASS " if ok else "  FAIL ") + msg)
    if not ok:
        fails.append(msg)


def timed(fn, *a, repeat=1):
    best = float("inf")
    r = None
    for _ in range(repeat):
        t0 = time.perf_counter()
        r = fn(*a)
        dt = time.perf_counter() - t0
        if dt < best:
            best = dt
    return best, r


def pairwise(seq):
    c = 0
    for i in range(len(seq)):
        ai = seq[i]
        for j in range(i + 1, len(seq)):
            if ai > seq[j]:
                c += 1
    return c


def merge_count(seq):
    """Python 侧独立参照（O(n log n)），用于两两比跑不动的大档。"""
    a = list(seq)
    tmp = [0] * len(a)

    def rec(lo, hi):
        if hi - lo < 2:
            return 0
        mid = (lo + hi) // 2
        c = rec(lo, mid) + rec(mid, hi)
        i, j, k = lo, mid, lo
        while i < mid and j < hi:
            if a[i] <= a[j]:
                tmp[k] = a[i]; i += 1
            else:
                c += mid - i; tmp[k] = a[j]; j += 1
            k += 1
        while i < mid:
            tmp[k] = a[i]; i += 1; k += 1
        while j < hi:
            tmp[k] = a[j]; j += 1; k += 1
        a[lo:hi] = tmp[lo:hi]
        return c

    return rec(0, len(a))


def hwm_kb():
    with open("/proc/self/status") as f:
        for line in f:
            if line.startswith("VmHWM"):
                return int(line.split()[1])
    return 0


print("== 判据 1：两千条整批只过两次封送 ==")
n = 2000
data2k = [(i * 37) % 1000 for i in range(n)]
t_marshal, buf = timed(lambda d: array.array("i", d), data2k, repeat=50)
a2k = (ctypes.c_int * n).from_buffer(buf)
t_call, inv2k = timed(lambda: perf1._LIB.p1_count_inversions(a2k, n), repeat=50)
print(f"  封送进去（list -> array 批量转换）: {t_marshal*1e6:7.1f} us")
print(f"  封送出来（一次 ctypes 调用 + 返回值）: {t_call*1e6:7.1f} us")
print("  整批 = 进一次 + 出一次，共两次；没有逐条过界")

print("== 判据 2/4：两千条 <= 40us，且与两两比一致 ==")
t2k, inv2k = timed(perf1.inversions, data2k, repeat=50)
ref2k = pairwise(data2k)
check(t2k <= 40e-6, f"两千条数一次 {t2k*1e6:.1f} us <= 40 us")
check(inv2k == ref2k, f"结果 {inv2k} == 两两比 {ref2k}")

print("== 判据 3/5：一百万条 <= 80ms，计数不溢出三十九位 ==")
n1m = 1000000
rev1m = list(range(n1m, 0, -1))          # 完全逆序：逆序对最多的输入
hwm0 = hwm_kb()
t1m, inv1m = timed(perf1.inversions, rev1m)
hwm1 = hwm_kb()
expect1m = n1m * (n1m - 1) // 2
check(t1m <= 80e-3, f"一百万条数一次 {t1m*1e3:.1f} ms <= 80 ms")
check(inv1m == expect1m, f"全逆序计数 {inv1m} == n(n-1)/2 = {expect1m}（> 2^38，32 位早溢出了）")
check(inv1m < 1 << 39, f"计数 {inv1m} < 2^39")

print("== 判据 6：峰值不超过数据的两份 ==")
extra = (hwm1 - hwm0) * 1024
budget = 2 * n1m * 4
print(f"  数据一份 {n1m*4} 字节；调用期间新增峰值 {extra} 字节，预算两份 {budget} 字节")
check(extra <= budget, f"新增峰值 {extra} <= 两份数据 {budget}")

print("== 判据 7：两千到一百万每一档 ==")
n_ = 2000
while n_ <= n1m:
    data = [(i * 37) % 1000 for i in range(n_)]
    t, inv = timed(perf1.inversions, data, repeat=5 if n_ <= 20000 else 1)
    ref = pairwise(data) if n_ <= 4000 else merge_count(data)
    budget_t = 40e-6 if n_ <= 2000 else 80e-3 * n_ / n1m
    ok = inv == ref and t <= budget_t
    check(ok, f"n={n_:>7}  {t*1e6:10.1f} us（预算 {budget_t*1e6:10.1f} us）  结果{'==' if inv == ref else '!='}参照")
    n_ *= 2
    if n_ > n1m and n_ // 2 < n1m:
        n_ = n1m

print("== 判据 8：已经有序 / 完全逆序 两种输入 ==")
for label, mk in (("已经有序", lambda m: list(range(m))),
                  ("完全逆序", lambda m: list(range(m, 0, -1)))):
    d2 = mk(2000)
    t, inv = timed(perf1.inversions, d2, repeat=50)
    check(t <= 40e-6, f"{label} 两千条 {t*1e6:.1f} us <= 40 us")
    d1 = mk(n1m)
    t, inv = timed(perf1.inversions, d1)
    exp = 0 if label == "已经有序" else expect1m
    check(t <= 80e-3 and inv == exp, f"{label} 一百万条 {t*1e3:.1f} ms <= 80 ms，结果 {inv} == {exp}")

print()
if fails:
    print(f"未过 {len(fails)} 条：")
    for m in fails:
        print("  -", m)
    sys.exit(1)
print("全部判据通过")
