# -*- coding: utf-8 -*-
"""缺数查找的正确性验收（题面五条里的前三条 + 绑定/多内核一致性）。

直接运行：python3 -I tests/test_missing.py

用 Python 自身构造“连续区间恰好挖掉一个数”的输入作为独立参考，
逐条断言：
  1. 返回值就是被挖掉的那个数，且确实不在输入里（健全性）；
  2. 缺最小值 / 中间某个 / 最大值都对（全位置穷尽小网格 + 随机中规模）；
  3. 输入只剩两个数（n=2，宽度 3）时也对，覆盖正/负/跨零区间与乱序；
  另外覆盖 n=0、负区间、跨零区间，并让 ctypes 绑定的 list 路径、
  array('i') 零拷贝路径、XOR 快符号、字节标记参考、以及强制
  scalar/avx2/avx512 内核两两一致。

规模档（16M/32M）与 12 ms 时限在 bench/bench_missing.py 里验收。
"""
import array
import os
import random
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import perf1  # noqa: E402

INT_MIN = -(2 ** 31)
INT_MAX = 2 ** 31 - 1

checks = 0


def check(cond, msg):
    global checks
    if not cond:
        raise AssertionError(msg)
    checks += 1


def make_case(lo, n, k, shuffle=False, rng=None):
    """[lo, lo+n] 共 n+1 个连续整数，删掉偏移 k（缺失值 lo+k），剩 n 个。"""
    vals = [lo + i for i in range(n + 1)]
    missing = vals.pop(k)
    if shuffle:
        rng.shuffle(vals)
    return vals, missing


def as_buf(vals):
    return array.array("i", vals)


def all_paths_agree(vals, lo, hi, expected, kernels=()):
    """所有绑定入口都必须返回 expected；kernels 里的强制内核也要一致。"""
    n = len(vals)
    check(perf1.find_missing(vals, lo, hi) == expected,
          "list 路径 n=%d [%d,%d] 缺=%d" % (n, lo, hi, expected))
    buf = as_buf(vals)
    check(perf1.find_missing_buffer(buf, lo, hi) == expected,
          "buffer(wrapper) 路径 n=%d [%d,%d] 缺=%d" % (n, lo, hi, expected))
    check(perf1.find_missing_fast_buffer(buf, lo, hi) == expected,
          "fast 符号 n=%d [%d,%d] 缺=%d" % (n, lo, hi, expected))
    marker = perf1.find_missing_marker_buffer(buf, lo, hi)
    check(marker == expected,
          "marker 参考 n=%d [%d,%d] 缺=%d got=%s" % (n, lo, hi, expected, marker))
    for kname in kernels:
        actual = perf1.missing_force_kernel(kname)
        if actual != kname:
            continue  # 本机不支持该宽度，C 侧测试也会跳过
        got = perf1.find_missing_fast_buffer(buf, lo, hi)
        check(got == expected,
              "强制内核 %s n=%d [%d,%d] 缺=%d got=%d"
              % (kname, n, lo, hi, expected, got))
    perf1.missing_force_kernel(None)


def main():
    rng = random.Random(20261212)
    print("选中内核：", perf1.missing_kernel())
    avail = []
    for name in ("scalar", "avx2", "avx512"):
        if perf1.missing_force_kernel(name) == name:
            avail.append(name)
    perf1.missing_force_kernel(None)
    print("可强制对拍的内核：", avail or ["scalar"])

    # ---- 题面点名的采样记录用例 + 仓库原有自检用例 ----
    fixed = [
        ([1, 2, 4, 5], 1, 5, 3),      # 仓库 test_perf1.c 原有用例：缺中间 3
        # 区间 [1,3]：n=2，最小值/中间/最大值三种缺席
        ([2, 3], 1, 3, 1),             # 缺最小值 1
        ([1, 3], 1, 3, 2),            # 缺中间 2
        ([1, 2], 1, 3, 3),            # 缺最大值 3
        # 区间 [0,2]：lo=0 时缺最小值的答案字面就是 0（故事里“缺最小能对”的情形）
        ([1, 2], 0, 2, 0),            # 缺最小值 0
        ([0, 2], 0, 2, 1),            # 缺中间 1
        ([0, 1], 0, 2, 2),            # 缺最大值 2
        # 跨零区间 [-1,1]：三种缺席
        ([0, 1], -1, 1, -1),          # 缺最小值 -1
        ([-1, 1], -1, 1, 0),          # 缺中间 0
        ([-1, 0], -1, 1, 1),          # 缺最大值 1
        # 全负区间 [-3,-1]
        ([-2, -1], -3, -1, -3),       # 缺最小值 -3
        ([-3, -1], -3, -1, -2),       # 缺中间 -2
        ([-3, -2], -3, -1, -1),       # 缺最大值 -1
        ([-2, 0, 1], -2, 1, -1),      # n=3 跨零缺中间 -1
        ([], 7, 7, 7),                # n=0，区间单点 [7,7] 唯一值缺席
    ]
    for vals, lo, hi, expect in fixed:
        all_paths_agree(vals, lo, hi, expect, kernels=avail)
        check(expect not in vals, "健全性：%d 不应在输入 %s 里" % (expect, vals))
    print("[1] 固定/题面用例 %d 组全部通过（含 n=2 六种位置与跨零/负区间）"
          % len(fixed))

    # ---- 题面开头的采样记录原尺寸：区间 1..1601（1601 个），输入 1600 个 ----
    for k, where in ((0, "min"), (800, "middle"), (1600, "max")):
        vals, missing = make_case(1, 1600, k)
        check(len(vals) == 1600 and missing == 1 + k,
              "1601/1600 采样记录 %s 构造" % where)
        check(missing not in vals, "1601/1600 %s 健全性" % where)
        all_paths_agree(vals, 1, 1601, missing, kernels=avail)
    print("[1b] 采样记录原尺寸 1601 应有 / 1600 实有，缺 min/中间/max 三组通过")

    # ---- 小网格：每个 n、每个 lo、每一个缺失位置都穷尽 ----
    los = (0, 1, -1, 2, -3, 100, -100)
    grid = 0
    for n in range(0, 61):
        hi_extra = n
        for lo in los:
            hi = lo + hi_extra
            for k in range(n + 1):
                vals, missing = make_case(lo, n, k)
                check(missing == lo + k, "make_case 缺失值")
                # 判据一：找出来的数确实不在输入里
                check(missing not in vals,
                      "缺失值 %d 出现在输入中（n=%d lo=%d k=%d）" % (missing, n, lo, k))
                check(lo <= missing <= hi, "缺失值越界")
                # 网格阶段只走两个主路径，SIMD 对拍放到随机组，控制耗时
                got_list = perf1.find_missing(vals, lo, hi)
                got_buf = perf1.find_missing_buffer(as_buf(vals), lo, hi)
                check(got_list == missing == got_buf,
                      "网格不一致 n=%d lo=%d k=%d list=%d buf=%d"
                      % (n, lo, k, got_list, got_buf))
                grid += 1
    print("[2] 穷尽小网格 %d 组（n=0..60 × 7 个起点 × 全部缺失位置）通过" % grid)

    # ---- 随机中规模 + 乱序 + 极端起点，所有强制内核逐一对拍 ----
    random_cases = 400
    for t in range(random_cases):
        n = rng.choice([0, 1, 2, 3, 4, 7, 8, 15, 16, 17, 31, 32, 33,
                        63, 64, 65, 127, 128, 129, 1000, 4096, 5000])
        kind = rng.randrange(4)
        if kind == 0:
            lo = rng.randint(-10 ** 6, 10 ** 6)
        elif kind == 1:
            lo = rng.choice([0, 1, -1, INT_MIN, INT_MIN + 1, INT_MAX - n - 1])
        elif kind == 2:
            lo = rng.randint(-300, 300)
        else:
            lo = rng.choice([INT_MIN, -1, 0, INT_MAX - n])
        hi = lo + n
        if hi > INT_MAX or lo < INT_MIN:
            lo = 0
            hi = n
        k = rng.randrange(n + 1)
        vals, missing = make_case(lo, n, k, shuffle=(t % 3 == 0), rng=rng)
        check(missing not in set(vals), "随机组健全性 t=%d" % t)
        all_paths_agree(vals, lo, hi, missing, kernels=avail)
    print("[3] 随机/乱序/极端起点 %d 组 × %s 全部一致"
          % (random_cases, "/".join(avail)))

    perf1.missing_force_kernel(None)
    print("\nTEST_MISSING_OK：%d 条断言全部通过，内核=%s"
          % (checks, perf1.missing_kernel()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
