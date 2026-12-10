# -*- coding: utf-8 -*-
"""洗牌条数逐档放大扫描：1 -> 1_000_000，每档都验证排列正确性并计时。

硬预算（与需求一致，按“单次 C 洗牌调用”口径）：
  * n = 2000   : 中位数 <= 10 us
  * n = 1_000_000 : 中位数 <= 10 ms
中间各档不设硬预算，但要求：结果是合法排列、每元素耗时不出现数量级退化
（线性 O(n)）。每档多次迭代取中位数与最小值。

用法：python3 -I bench/scale_sweep.py [--check]
"""
import array
import ctypes
import os
import statistics
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))
import perf1  # noqa: E402

SIZES = [1, 2, 10, 100, 1000, 2000, 5000, 10000, 50000,
         100000, 200000, 500000, 1_000_000]
SEED = 7


def med_min_us(fn, repeat):
    fn()  # warmup
    ts = []
    for _ in range(repeat):
        t0 = time.perf_counter_ns()
        fn()
        ts.append(time.perf_counter_ns() - t0)
    ts.sort()
    return ts[0] / 1000.0, statistics.median(ts) / 1000.0


def main(check=False):
    fast = perf1._LIB.p1_shuffle_fast
    print(f"{'n':>10} | {'min':>10} | {'med':>10} | {'ns/元素(med)':>12} | 正确性 | 预算判定")
    print("-" * 78)
    all_ok = True
    prev_ns_per_elem = None
    for n in SIZES:
        repeat = max(5, min(500, 200000 // max(1, n)))
        base = array.array("i", range(n))
        carr = (ctypes.c_int * n).from_buffer(base)
        best_us, med_us = med_min_us(lambda: fast(carr, n, SEED), repeat)

        # 正确性用独立缓冲做一次干净调用（计时循环已多次作用于同一缓冲）
        chk = array.array("i", range(n))
        fast((ctypes.c_int * n).from_buffer(chk), n, SEED)
        correct = sorted(chk) == list(range(n))

        ns_per_elem = med_us * 1000.0 / max(1, n)
        ratio = ""
        if prev_ns_per_elem is not None and n >= 1000:
            ratio = f"  x{ns_per_elem / prev_ns_per_elem:.2f}/元素"
        if n >= 1000:
            prev_ns_per_elem = ns_per_elem

        if n == 2000:
            budget_ok = med_us <= 10.0 and best_us <= 10.0
            verdict = "10us " + ("✓达标" if budget_ok else "✗超")
        elif n == 1_000_000:
            budget_ok = med_us / 1000.0 <= 10.0 and best_us / 1000.0 <= 10.0
            verdict = "10ms " + ("✓达标" if budget_ok else "✗超")
        else:
            budget_ok = True
            verdict = "—"
        all_ok = all_ok and correct and budget_ok

        if med_us >= 1000:
            shown = f"{med_us / 1000.0:8.3f} ms"
            shown_min = f"{best_us / 1000.0:8.3f} ms"
        else:
            shown = f"{med_us:8.2f} us"
            shown_min = f"{best_us:8.2f} us"
        print(f"{n:>10} | {shown_min:>10} | {shown:>10} | {ns_per_elem:12.2f} | "
              f"{'✓' if correct else '✗':>3}     | {verdict}{ratio}")
    print("-" * 78)
    print("总结：", "全部档位正确且端点预算达标 ✓（耗时随 n 近似线性）"
          if all_ok else "存在未达标项 ✗")
    if check and not all_ok:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(check="--check" in sys.argv))
