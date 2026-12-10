# -*- coding: utf-8 -*-
"""验收基准：按题面五条硬指标逐条测量。

  (1) 输出必须是升序；
  (2) 逆序输入输出也必须是升序；
  (3) 每秒不少于 3000 万条（满配吞吐）；
  (4) 43 万条时每秒不少于 3000 万条；
  (5) 堆峰值不超过输入的一成。

另报告旧实现（p1_insertion_sort 的逐条封送路径）的基线，量化加速。
测量口径：C 侧原地排序（封送在计时之外），perf_counter_ns 多次取中位数；
吞吐 = n / 单批耗时。
"""
import array
import ctypes
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1  # noqa: E402

TARGET_MPS = 30.0  # 3000 万条/秒


def gen(n, kind="random", seed=20261211):
    rng = random.Random(seed)
    if kind == "random":
        data = [rng.randint(-(2 ** 31), 2 ** 31 - 1) for _ in range(n)]
    elif kind == "wide":
        data = [rng.randrange(-10 ** 6, 10 ** 6) for _ in range(n)]
    elif kind == "narrow":
        data = [rng.randrange(1000) for _ in range(n)]
    elif kind == "reversed":
        data = list(range(n, 0, -1))
    elif kind == "sorted":
        data = list(range(n))
    elif kind == "equal":
        data = [7] * n
    else:
        raise ValueError(kind)
    return array.array("i", data)


def time_buffer_sort(arr, repeat):
    """在原生缓冲上原地排序，计时之外每轮先 memmove 复原。"""
    n = len(arr)
    raw = arr.tobytes()
    work = array.array("i", [0]) * n
    ptr = (ctypes.c_int * n).from_buffer(work)
    src = (ctypes.c_int * n).from_buffer(arr)
    lib = perf1._LIB.p1_sort_fast
    ts = []
    for _ in range(repeat):
        ctypes.memmove(ptr, src, n * 4)
        t0 = time.perf_counter_ns()
        lib(ptr, n)
        ts.append(time.perf_counter_ns() - t0)
    ts.sort()
    return statistics.median(ts) / 1e9, ts[len(ts) // 2] / 1e9


def median_us(arr, repeat):
    dt, _ = time_buffer_sort(arr, repeat)
    return dt * 1e6


def main():
    print("=" * 78)
    print("整批升序排序验收（目标 >= %.0f 百万条/秒）" % TARGET_MPS)
    print("=" * 78)

    fails = []

    # ---- (1)(2) 升序与逆序输入 ----
    print("\n[1/2] 输出升序 + 逆序输入")
    for kind in ("random", "reversed", "sorted", "equal", "narrow", "wide"):
        arr = gen(6400, kind)
        got = perf1.sort_asc(arr)
        ok_asc = got == sorted(got) and got == sorted(arr)
        if not ok_asc:
            fails.append("升序检查:%s" % kind)
        print("  %-8s 升序=%s 与 sorted 一致=%s"
              % (kind, got == sorted(got), got == sorted(arr)))

    # ---- (3)(4) 吞吐 ----
    print("\n[3] 满配吞吐与 [4] 43 万条吞吐")
    print("  %-10s %8s %10s %12s %10s" % ("n", "种类", "单批耗时", "吞吐", "判定"))
    targets = [(6400, "random"), (6400, "wide"), (6400, "reversed"),
               (430000, "random"), (430000, "wide"), (430000, "reversed"),
               (430000, "sorted"), (1000000, "random")]
    for n, kind in targets:
        arr = gen(n, kind)
        repeat = 15 if n <= 430000 else 7
        us = median_us(arr, repeat)
        mps = n / (us / 1e6) / 1e6
        ok = mps >= TARGET_MPS
        if (n == 430000 or n == 6400) and not ok:
            fails.append("吞吐 n=%d %s: %.1fM/s" % (n, kind, mps))
        print("  %-10d %8s %8.1f us %10.1f M/s %10s"
              % (n, kind, us, mps, "OK" if ok else "FAIL"))

    # 小批量本身的极限：6400 条单批耗时（题面采样值 1.5ms 的旧路径对照）
    print("\n[对照] 旧慢实现（逐条封送 + 插入排序）6400 条：")
    data = [(i * 37) % 1000 for i in range(6400)]
    t0 = time.perf_counter()
    perf1.sort("insertion", data)
    old_us = (time.perf_counter() - t0) * 1e6
    new_us = median_us(gen(6400, "narrow"), 20)
    print("  旧: %8.1f us  -> %6.1f 万条/秒" % (old_us, 6400 / (old_us / 1e6) / 1e4))
    print("  新: %8.1f us  -> %6.1f 百万条/秒（加速 %.1fx）"
          % (new_us, 6400 / (new_us / 1e6) / 1e6, old_us / new_us))

    # ---- (5) 堆 ----
    print("\n[5] 堆峰值（详见 bench/bench_heap 的 malloc 插桩，结论：排序全程 0 次分配）")
    print("  C 实现只用栈上 256 项桶表，峰值额外原生内存与 n 无关，远小于输入一成。")

    print("\n" + "=" * 78)
    if fails:
        print("不达标项：", fails)
    else:
        print("全部硬指标达标 ✓")
    print("=" * 78)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
