# -*- coding: utf-8 -*-
"""快排 Python 层正确性套件：三条路径 × 多规模 × 多分布，全部与
Python 内置 sorted（升序 oracle）逐元素相等；并核对旧事故内核仍可对照。

直接运行：python3 -I tests/test_quick_py.py（需先 make）。
"""
import array
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import quick_lab as ql  # noqa: E402
import perf1  # noqa: E402

fails = 0
cases = 0


def check(cond, msg):
    global fails, cases
    cases += 1
    print(("  PASS " if cond else "  FAIL ") + msg)
    if not cond:
        fails += 1


def main():
    print("engine =", ql.ENGINE_ID)

    # 1) 小规模 × 全分布 × 三条路径
    small_sizes = [0, 1, 2, 3, 7, 16, 20, 21, 24, 32, 64, 65, 100, 999]
    for n in small_sizes:
        for name, gen in ql.PATTERNS.items():
            seq = gen(n) if name != "rand32" else ql.random_data(n, seed=n + 1)
            want = sorted(seq)
            r_list = ql.QuickEngine("fast").sort_list(seq)
            check(r_list == want, "sort_list n=%d pat=%s" % (n, name))
            buf = array.array("i", seq)
            ql.QuickEngine("fast").sort_buffer(buf)
            check(list(buf) == want, "sort_buffer n=%d pat=%s" % (n, name))
            r_legacy = perf1.sort("quick", seq)
            check(r_legacy == want, 'perf1.sort("quick") n=%d pat=%s' % (n, name))

    # 2) 规模点 × 任务点名分布（canonical / sorted / reverse）+ 随机/重复
    for n in (2000, 20000, 100000, 1_000_000):
        for name in ("canonical", "sorted", "reverse", "rand32", "dup100", "same"):
            seq = ql.PATTERNS[name](n)
            want = sorted(seq)
            r = ql.QuickEngine("fast").sort_list(seq)
            check(r == want, "大点 sort_list n=%d pat=%s（%d 项）" % (n, name, n))
            buf = array.array("i", seq)
            ql.QuickEngine("fast").sort_buffer(buf)
            check(list(buf) == want, "大点 sort_buffer n=%d pat=%s" % (n, name))

    # 3) 边界值：INT 极值混入、全相同、单元素、空数组
    edge = [0, -1, 1, -2147483648, 2147483647, -2147483648, 2147483647, 0]
    check(ql.quick_sort(edge) == sorted(edge), "INT 边界值排序正确")
    check(ql.quick_sort([42] * 5000) == [42] * 5000, "5000 全相同恒等")
    check(ql.quick_sort([]) == [], "空数组")
    check(ql.quick_sort([7]) == [7], "单元素")

    # 4) 入参不被修改（list 路径在内部缓冲上排序）
    src = ql.canonical_data(2000)
    src_copy = src[:]
    _ = ql.quick_sort(src)
    check(src == src_copy, "sort_list 不修改调用方 list")

    # 5) ABI 符号路径与旧基线都可用且正确
    data = ql.canonical_data(5000)
    check(ql.QuickEngine("abi").sort_list(data) == sorted(data),
          "QuickEngine(kernel='abi') 走 p1_quick_sort 正确")
    naive = ql.QuickEngine("naive").sort_list_naive(data)
    check(naive == sorted(data), "旧 p1_quick_sort_naive 基线结果仍正确（对照保留）")

    print("\ntest_quick_py: %d 项断言，%d 失败" % (cases, fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
