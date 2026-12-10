# -*- coding: utf-8 -*-
"""
Top-K 分档验收（以 `python3 -I bench/bench_topk.py` 运行）：
  - 1M 起整批两次封送（array 零拷贝），逐档放大到 10M；
  - 取前十耗时与完整排序（C qsort / Python sorted）对照；
  - 正确性对照完整排序；堆占比 = k / n；封送次数实测；
  - 旧实现（全量冒泡）只在小规模跑，给出加速比。
"""
import array
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1  # noqa: E402

K = 10
LIMITS_MS = {1_000_000: 50.0, 10_000_000: 500.0}   # 需求第 2、3 条


def gen(n, seed=20261211):
    """32 位 LCG 直接灌进 array('i')，不产生 Python 整数列表。"""
    a = array.array("i")
    s = seed & 0xffffffff
    for _ in range(n):
        s = (s * 1103515245 + 12345) & 0xffffffff
        a.append(s - 0x80000000)
    return a


def top_k_old(seq, k=K):
    """旧路径：C 侧整份拷贝 + 冒泡全排序后取前 k。"""
    n = len(seq)
    a = (perf1.ctypes.c_int * n).from_buffer(seq)
    out = (perf1.ctypes.c_int * k)()
    perf1._LIB.p1_top_k(a, n, out, k)
    return list(out)


def timed(fn, *args, repeat):
    best = float("inf")
    r = None
    for _ in range(repeat):
        t0 = time.perf_counter()
        r = fn(*args)
        dt = time.perf_counter() - t0
        if dt < best:
            best = dt
    return best, r


def main():
    print("== Top-K 分档验收 (k=%d) ==" % K)

    # 小规模：旧实现 vs 新实现，量化加速比
    n0 = 2_000
    small = gen(n0)
    dt_old, r_old = timed(top_k_old, small, repeat=3)
    dt_new_s, r_new_s = timed(perf1.top_k_fast, small, K, repeat=20)
    print(f"\n[n={n0}] 旧(全量冒泡) {dt_old*1e3:9.2f} ms | 新(有界堆) "
          f"{dt_new_s*1e3:7.3f} ms | 加速 {dt_old/dt_new_s:8.1f}x | 结果一致={r_old == r_new_s}")

    scales = [1_000_000, 2_000_000, 5_000_000, 10_000_000]
    print("\n  n          取前十(ms)  完整排序(ms)  堆/输入    封送  正确性  预算")
    for n in scales:
        data = gen(n)
        repeat = 5 if n <= 2_000_000 else 3

        # 每批只进/出各一次封送；repeat 次重复调用每次都是独立的一批
        perf1.reset_marshal_count()
        dt, got = timed(perf1.top_k_fast, data, K, repeat=repeat)
        marshals_per_batch = perf1.marshal_call_count() // repeat   # 每批 C 调用数
        crossings = marshals_per_batch * 2                           # 进 + 出

        t0 = time.perf_counter()
        ref = sorted(data, reverse=True)[:K]
        dt_sort = time.perf_counter() - t0

        ok = got == ref
        ratio = K / n
        budget = LIMITS_MS.get(n)
        budget_s = "—" if budget is None else (
            "PASS(%.0fms)" % budget if dt * 1e3 <= budget else "FAIL(%.0fms)" % budget)
        print(f"{n:>11d} {dt*1e3:10.2f}  {dt_sort*1e3:12.2f}  "
              f"{ratio:8.3%}  {crossings:>3d}次  {'OK' if ok else 'BAD':<5s}  {budget_s}")

    # 边界：只有十个元素
    ten = gen(10)
    got = perf1.top_k_fast(ten, 10)
    print("\n[n=10, k=10] 结果=%s" % got)
    print("  有序=%s 与完整排序一致=%s 长度=%d"
          % (got == sorted(got, reverse=True), got == sorted(ten, reverse=True), len(got)))


if __name__ == "__main__":
    main()
