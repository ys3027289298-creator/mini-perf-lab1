# -*- coding: utf-8 -*-
"""基线：逐条调用，每条都过一次封送。"""
import sys
import time
import os

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1


def timed(fn, *a, repeat=1):
    t0 = time.perf_counter()
    for _ in range(repeat):
        r = fn(*a)
    t1 = time.perf_counter()
    return (t1 - t0) / repeat, r


def main():
    n = 2000
    data = [(i * 37) % 1000 for i in range(n)]
    print("n =", n)
    for kind in ("bubble", "insertion", "selection", "merge", "quick", "heap"):
        dt, _ = timed(perf1.sort, kind, data)
        print(f"  sort/{kind:10s} {dt*1e3:8.2f} ms")
    s = sorted(data)
    dt, _ = timed(perf1.search, s, s[n // 2])
    print(f"  search              {dt*1e6:8.2f} us")
    dt, _ = timed(perf1.kth, data, n // 2)
    print(f"  kth                 {dt*1e3:8.2f} ms")
    dt, _ = timed(perf1.top_k, data, 10)
    print(f"  top10               {dt*1e3:8.2f} ms")
    dt, _ = timed(perf1.dedup, data)
    print(f"  dedup               {dt*1e3:8.2f} ms")
    dt, _ = timed(perf1.inversions, data)
    print(f"  inversions          {dt*1e3:8.2f} ms")
    dt, _ = timed(perf1.range_sum, s, 0, n)
    print(f"  range_sum           {dt*1e6:8.2f} us")
    print()
    print("逐条调用：上面每次调用都过一次封送")


if __name__ == "__main__":
    main()
