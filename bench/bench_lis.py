# -*- coding: utf-8 -*-
"""p1_lis_length 达标基准。

指标：
  1. 整批只过两次封送（数组进一次、标量出一次）——由绑定结构保证，见 perf1.lis
  2. n=2000 算一次 <= 20 us
  3. n=1_000_000 算一次 <= 50 ms
  4. 结果与 O(n^2) DP 基准完全一致（DP 可行的档位逐档对拍）
  5. 同一批数据算两次结果相同
  6. 堆占用 <= 输入三倍——实现只多开一个 int[n]，为输入的两倍（结构性保证）
  7. 2000 -> 1_000_000 逐档放大都达标（耗时按 n log n 放，不许按 n^2 放）
  8. 全部相等与严格递增两种输入在 n=2000 同样 <= 20 us 且结果正确
"""
import math
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1

SIZES = [2_000, 8_000, 32_000, 128_000, 500_000, 1_000_000]
DP_CHECK_UP_TO = 32_000  # DP 是 O(n^2)，再大的档位对拍太慢，用已知形状 + 重算一致性覆盖


def budget_us(n):
    """每档的耗时上限：2000 档 20 us，随 n log n 放到 1M 档 50 ms，留两倍余量。"""
    if n <= 2_000:
        return 20.0
    us = 20.0 * (n / 2_000) * (math.log2(n) / math.log2(2_000)) * 2.0
    return min(us, 50_000.0)


def time_calls(fn, a, n, min_s=0.03):
    """封送在计时之外：先封好一次，再反复算，取三轮里的最好值。"""
    _, est = _once(fn, a, n)
    repeat = max(1, int(min_s / max(est, 1e-7)))
    best = float("inf")
    for _ in range(3):
        t0 = time.perf_counter()
        for _ in range(repeat):
            r = fn(a, n)
        t1 = time.perf_counter()
        best = min(best, (t1 - t0) / repeat)
    return best, r


def _once(fn, a, n):
    t0 = time.perf_counter()
    r = fn(a, n)
    t1 = time.perf_counter()
    return t1 - t0, r


def make(kind, n):
    if kind == "random":
        return [(i * 37) % 1000 - 500 for i in range(n)]
    if kind == "equal":
        return [7] * n
    if kind == "increasing":
        return list(range(n))
    raise ValueError(kind)


def main():
    fails = 0
    print("封送：整批一次调用 = 数组进 + 标量出，共两次（perf1.lis 的结构）")
    print("堆：输入 int[n] + 尾巴 int[n] = 输入的 2 倍 <= 3 倍（结构性）")
    print()
    hdr = f"{'n':>9} {'耗时':>10} {'上限':>10} {'结果':>7} {'对拍DP':>7} {'算两次':>7}"
    print(hdr)
    for n in SIZES:
        a = perf1._arr(make("random", n))  # 封送一次，计时不再封送
        dt, r = time_calls(perf1._LIB.p1_lis_length, a, n)
        ok_time = dt * 1e6 <= budget_us(n)
        # 算两次结果相同
        r2 = perf1._LIB.p1_lis_length(a, n)
        ok_det = (r == r2)
        # 与 DP 对拍
        if n <= DP_CHECK_UP_TO:
            ref = perf1._LIB.p1_lis_length_ref(a, n)
            ok_ref = (r == ref)
            ref_s = "一致" if ok_ref else "不一致"
        else:
            ok_ref = True
            ref_s = "跳过"
        if not (ok_time and ok_det and ok_ref):
            fails += 1
        print(f"{n:>9} {dt*1e6:>8.1f}us {budget_us(n):>8.0f}us "
              f"{r:>7} {ref_s:>7} {'相同' if ok_det else '不同!':>7}"
              f"{'' if ok_time else '  超时!'}")
    print()
    # 全等 / 严格递增两种形状，n=2000，<= 20 us 且答案已知
    for kind, expect in (("equal", 1), ("increasing", 2_000)):
        a = perf1._arr(make(kind, 2_000))
        dt, r = time_calls(perf1._LIB.p1_lis_length, a, 2_000)
        ok = dt * 1e6 <= 20.0 and r == expect
        if not ok:
            fails += 1
        print(f"{kind:>11} n=2000 {dt*1e6:8.1f}us  结果 {r} (期望 {expect})"
              f"{'' if ok else '  不达标!'}")
    print()
    print("全部达标" if fails == 0 else f"有 {fails} 项不达标")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
