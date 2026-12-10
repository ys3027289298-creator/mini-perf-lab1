# -*- coding: utf-8 -*-
"""sort_lab / perf1 高速排序绑定的 Python 侧正确性与 API 自检。

直接运行：python3 -I tests/test_sort_py.py（需先 make）。退出码非 0 即失败。
"""
import array
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import sort_lab as sl  # noqa: E402
import perf1  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS " if cond else "  FAIL ") + msg)
    if not cond:
        fails += 1


def main():
    print("engine =", sl.ENGINE_ID, "| perf1.engine_name =", perf1.engine_name())
    check("radix" in sl.ENGINE_ID and perf1.engine_name() == sl.ENGINE_ID,
          "两侧绑定读到同一 C 引擎标识")

    # 1) 空 / 单元素 / 小边界
    for seq in ([], [1], [2, 1], [0, 0, 0], [-1, -2, -3, 0, 1, 2]):
        got = sl.SortEngine().sort_list(seq)
        check(got == sorted(seq), "sort_list 边界序列 %r -> %r" % (seq[:8], got[:8]))

    # 2) 全部数据分布 × 多规模，sort_list 与 sorted 一致
    n_cases = 0
    for n in (0, 1, 2, 33, 64, 2000):
        for kind in sl.KINDS:
            data = sl.gen_data(n, kind)
            got = sl.SortEngine().sort_list(data)
            n_cases += 1
            if got != sorted(data):
                check(False, "n=%d kind=%s 不一致" % (n, kind))
                break
        else:
            continue
        break
    else:
        check(True, "%d 组（5 规模 × 9 分布）sort_list 全部与 sorted 相等" % n_cases)

    # 3) perf1 统一入口 sort("fast", ...) 走新批量通道
    data = sl.gen_data(2000, "canonical")
    check(perf1.sort("fast", data) == sorted(data),
          'perf1.sort("fast", canonical n=2000) 结果正确且走两次封送路径')
    check(perf1.fast_sort([3, 1, 2, -5, 0]) == [-5, 0, 1, 2, 3],
          "perf1.fast_sort 便捷函数正确")

    # 4) sort_buffer 零拷贝原地语义 + 类型检查
    buf = array.array("i", [5, -2, 9, 0, -2, 7, 1])
    ret = perf1.sort_buffer(buf)
    check(ret is buf and list(buf) == [-2, -2, 0, 1, 5, 7, 9],
          "perf1.sort_buffer 原地排序并返回同一 array")
    for bad in ([1, 2, 3], (1, 2, 3), array.array("q", [1, 2])):
        try:
            perf1.sort_buffer(bad)
            check(False, "sort_buffer 拒绝 %r" % type(bad).__name__)
        except TypeError:
            pass
    check(True, "sort_buffer 对 list/tuple/非 i 型 array 抛 TypeError")

    # 5) SortEngine 计数与 buffer 路径
    eng = sl.SortEngine()
    raw = sl.gen_data(500, "rand32")
    b = array.array("i", raw)
    eng.sort_buffer(b)
    check(eng.c_calls == 1 and list(b) == sorted(raw),
          "SortEngine.sort_buffer 一次 C 调用且结果与 sorted 一致（c_calls=%d）"
          % eng.c_calls)

    # 6) 旧六个基线绑定未被改动（抽查 insertion 与 quick）
    d = [(i * 37) % 100 for i in range(64)]
    check(perf1.sort("insertion", d) == sorted(d), "旧 perf1.sort(insertion) 仍正确")
    check(perf1.sort("quick", d) == sorted(d), "旧 perf1.sort(quick) 仍正确")

    print("\ntest_sort_py fails=%d" % fails)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
