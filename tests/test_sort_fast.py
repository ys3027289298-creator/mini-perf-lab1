#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_sort_fast.py —— 快排序 ctypes 绑定的对拍测试（纯标准库）。

覆盖：
  - perf1.sort_fast(list) / perf1.sort("fast", list)
  - perf1.sort("radix", list)（p1_radix_sort 已转调快内核）
  - perf1.sort_fast_buffer(array('i')) 零拷贝就地路径
  - 原有六种排序绑定的小样本回归
  - 边界值、重复形态、多种子随机、cutoff 附近规模

运行：python3 -I tests/test_sort_fast.py
"""
import array
import os
import random
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))

import perf1  # noqa: E402

CASES = 0
FAILS = 0


def signed32(h):
    h &= 0xFFFFFFFF
    return h if h < 2 ** 31 else h - 2 ** 32


def check(data, label):
    global CASES, FAILS
    CASES += 1
    ref = sorted(data)
    tries = [
        ("sort_fast", perf1.sort_fast(list(data))),
        ("sort:fast", perf1.sort("fast", list(data))),
        ("sort:radix", perf1.sort("radix", list(data))),
    ]
    buf = array.array("i", data)
    perf1.sort_fast_buffer(buf)
    tries.append(("buffer", list(buf)))
    rbuf = array.array("i", data)
    perf1.radix_sort_buffer(rbuf)
    tries.append(("radix_buffer", list(rbuf)))

    for name, got in tries:
        if got is None:
            continue
        if got != ref:
            FAILS += 1
            print("FAIL %s [%s] n=%d first diff:" % (label, name, len(data)))
            for i, (x, y) in enumerate(zip(got, ref)):
                if x != y:
                    print("  at %d got=%r ref=%r" % (i, x, y))
                    break
            if len(got) != len(ref):
                print("  length got=%d ref=%d" % (len(got), len(ref)))


def main():
    global CASES, FAILS
    # 固定边界
    check([], "empty")
    check([0], "zero")
    check([7], "single")
    check([2, 1], "two")
    check([1, 2, 3, 4, 5], "sorted")
    check([5, 4, 3, 2, 1], "reverse")
    check([42] * 1000, "equal-1000")
    check([-2 ** 31, 2 ** 31 - 1, 0, -1, 1, -2 ** 31, 2 ** 31 - 1, 0], "extremes")

    def hash32(i):
        h = (i * 2654435761) & 0xFFFFFFFF
        return h if h < 2 ** 31 else h - 2 ** 32

    check([hash32(i) for i in range(300)], "hash-permutation-300")

    # cutoff 48 附近
    for n in (47, 48, 49, 63, 64, 65, 255, 256, 257):
        check([signed32(i * 1103515245 + 12345) for i in range(n)],
              "lcg-full-n%d" % n)
        check([(i % 7) - 3 for i in range(n)], "narrow-n%d" % n)
        check([7 if i % 100 < 92 else (i % 201) - 100 for i in range(n)],
              "mostly-n%d" % n)

    # 多种子随机全范围 / 窄范围
    rng = random.Random(20261212)
    for seed in range(40):
        r = random.Random(1000 + seed)
        for n in (1, 2, 3, 17, 48, 49, 100, 999, 5000):
            mode = seed % 4
            if mode == 0:
                data = [r.randint(-2 ** 31, 2 ** 31 - 1) for _ in range(n)]
            elif mode == 1:
                data = [r.randint(-10, 10) for _ in range(n)]
            elif mode == 2:
                data = [r.choice([-100, -1, 0, 1, 2, 7, 42, 1000]) for _ in range(n)]
            else:
                data = [r.choice([2 ** 31 - 1, -2 ** 31]) for _ in range(n)]
            check(data, "random-seed%d-n%d-mode%d" % (seed, n, mode))

    # 原有六种慢排序绑定回归（小样本，确认绑定改动没有影响旧入口）
    base = [(i * 37) % 100 - 50 for i in range(64)]
    ref = sorted(base)
    for kind in ("bubble", "insertion", "selection", "merge", "quick", "heap"):
        CASES += 1
        got = perf1.sort(kind, base)
        if got != ref:
            FAILS += 1
            print("FAIL legacy sort/%s" % kind)

    print("test_sort_fast.py: cases=%d fails=%d cutoff=%s"
          % (CASES, FAILS, perf1.fast_cutoff()))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
