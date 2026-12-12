# -*- coding: utf-8 -*-
"""p1_is_subset 基准：题面场景 + 规模扫描，计时只含 C 本体（array 零拷贝）。

口径：每个场景先跑一次热身（首次缺页不计入），再取 7 轮最小值。
门禁按题面：四百万规模 ≤ 29 ms。列表路径另列一行作对照，量化封送成本。
"""
import array
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1

LIMIT_MS = 29.0
N = 4_000_000


def best_ms(fn, reps=7):
    fn()
    best = float("inf")
    r = None
    for _ in range(reps):
        t0 = time.perf_counter()
        r = fn()
        best = min(best, (time.perf_counter() - t0) * 1e3)
    return best, r


def even(n):
    return array.array("i", range(0, 2 * n, 2))


def main():
    print(f"n = {N:,} 每条（题面门禁 {LIMIT_MS:.0f} ms）")
    rows = []

    base = array.array("i", range(N))
    twin = array.array("i", range(N))
    rows.append(("完全一样", base, twin, True))

    tail = array.array("i", range(N))
    tail[N - 1] = N
    rows.append(("差一个元素（末尾）", base, tail, False))

    mid = array.array("i", range(N))
    mid[N // 2] = mid[N // 2 - 1]
    rows.append(("差一个元素（中间，重复值）", base, mid, False))

    rows.append(("第一比第二长一个", base, array.array("i", range(N - 1)), False))
    rows.append(("空序列", array.array("i"), base, True))

    whole = array.array("i", range(2 * N))
    rows.append(("偶数序列含于 0..2N-1", even(N), whole, True))
    rows.append(("完全不重叠", array.array("i", range(1, 2 * N, 2)), even(N), False))

    worst = 0.0
    for tag, a, b, want in rows:
        ms, r = best_ms(lambda: perf1.is_subset(a, b))
        ok = (r is want) and ms <= LIMIT_MS
        worst = max(worst, ms)
        print(f"  {tag:<24s} r={str(r):<5s} {ms:8.3f} ms  {'PASS' if ok else 'FAIL'}")

    print("\n规模扫描（完全一样，验证线性）：")
    for n in (250_000, 500_000, 1_000_000, 2_000_000, 4_000_000, 8_000_000):
        a = array.array("i", range(n))
        b = array.array("i", range(n))
        ms, r = best_ms(lambda: perf1.is_subset(a, b))
        print(f"  n={n:>9,}  {ms:8.3f} ms  r={r}")

    lst = list(base)
    t0 = time.perf_counter()
    r = perf1.is_subset(lst, lst)
    list_ms = (time.perf_counter() - t0) * 1e3
    print(f"\n列表路径（含两次整表封送，对照用，不参与门禁） "
          f"{list_ms:.1f} ms  r={r}")

    print(f"\n最慢场景 {worst:.3f} ms / 门禁 {LIMIT_MS:.0f} ms -> "
          f"{'PASS' if worst <= LIMIT_MS else 'FAIL'}")
    return 0 if worst <= LIMIT_MS else 1


if __name__ == "__main__":
    sys.exit(main())
