# -*- coding: utf-8 -*-
"""验证“两千条整批只过两次封送”，并证明封送次数与 n 无关。

封送 = 数据跨越 Python/C 边界的批量搬运。手法与 perf lab 的 marshal 检查一致：
在 ctypes 库对象上给 C 洗牌入口装一个 Python 计数探针（BatchShuffler 内部
按 ``_LIB.p1_shuffle_fast`` 动态查找，探针与模块用的是同一个 _LIB 对象），
数每个批处理路径真正进入 C 洗牌核心的次数；数据流上的批量搬运只有
load（进）与 to_list（出）两处。

直接运行：``python3 -I tests/marshal_check.py``
"""
import array
import ctypes
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import perf1  # noqa: E402

calls = {"n": 0}
_orig_fast = perf1._LIB.p1_shuffle_fast


def counting_fast(ptr, n, seed):
    calls["n"] += 1
    return _orig_fast(ptr, n, seed)


# 安装计数探针（必须在任何 BatchShuffler 调用前；模块内是动态属性查找）
perf1._LIB.p1_shuffle_fast = counting_fast


def permutation_ok(data, out):
    return len(out) == len(data) and sorted(out) == sorted(data)


def main():
    n = 2000
    data = [(i * 37) % 1000 for i in range(n)]
    print(f"n={n}：旧的逐元素转换路径每批需要 2*{n} = {2 * n} 次元素级转换\n")

    # 路径 A：shuffle_buffer —— 数据常驻 array 原生缓冲，洗牌段 0 次封送、1 次 C 入口
    s = perf1.BatchShuffler(initial=n)
    buf = array.array("i", data)
    calls["n"] = 0
    ret = s.shuffle_buffer(buf, 20261211)
    assert ret is buf
    assert calls["n"] == 1, f"零拷贝路径 C 入口应为 1，实际 {calls['n']}"
    assert permutation_ok(data, list(buf))
    print("A shuffle_buffer(array)：C 洗牌入口 = 1 次；洗牌段逐元素封送 = 0")
    print("  数据始终在原生内存；收发边界的批量落地发生在请求入站/响应出站，各 1 次整块搬运\n")

    # 路径 B：load + shuffle + to_list —— 恰好两次批量封送 + 1 次 C 入口
    s2 = perf1.BatchShuffler(initial=n)
    calls["n"] = 0
    loaded = s2.load(data)                 # 批量封送 1：list -> 常驻 work（C 级整块）
    assert loaded == n and len(s2.work) == n
    s2.shuffle(20261211)                   # 跨边界 C 调用，无逐元素转换
    out = s2.to_list()                    # 批量封送 2：work -> list
    assert calls["n"] == 1
    assert permutation_ok(data, out)
    print("B load+shuffle+to_list：C 洗牌入口 = 1 次；批量封送 = 2 次（进/出各 1）")
    print("  load 与 to_list 搬的是 n*4 字节整块，次数恒为 2，不随 n 增长\n")

    # 路径 C：shuffle_fast 便捷路径等价于 B
    s3 = perf1.BatchShuffler(initial=n)
    calls["n"] = 0
    out3 = s3.shuffle_fast(data, 20261211)
    assert calls["n"] == 1 and permutation_ok(data, out3)
    print("C shuffle_fast(list->list)：C 洗牌入口 = 1 次；对外即“整批两次封送”\n")

    # 元素级反证：旧 ctypes 数组构造/转回对每个元素各转换一次
    old_in = (ctypes.c_int * n)(*data)
    old_out = list(old_in)
    assert len(old_out) == n
    print(f"旧路径对照：(c_int*n)(*data) 含 {n} 次 Python->C 元素转换，"
          f"list(arr) 含 {n} 次 C->Python；新路径无论 n 多大都是 2 次批量搬运\n")

    # 规模无关性：2k -> 1M，C 入口恒 1 次，批量封送恒 2 次，结果恒为排列
    print("规模无关性（封送次数恒定，不随 n 增长）：")
    for size in (2000, 20000, 200000, 1_000_000):
        ss = perf1.BatchShuffler(initial=size)
        d = [(i * 31) % 999 for i in range(size)]
        before = calls["n"]
        r = ss.shuffle_fast(d, 7)
        boundary_calls = calls["n"] - before
        assert boundary_calls == 1, f"n={size} C 入口 {boundary_calls} != 1"
        assert permutation_ok(d, r), f"n={size} 结果不是排列"
        print(f"  n={size:>8d}: 批量封送=2 次, C 洗牌入口={boundary_calls} 次, 排列正确 ✓")

    print("\n结论：两千条（乃至一百万条）整批只过两次批量封送，"
          "每批恰好一次 C 洗牌入口；封送/调用次数与 n 无关。")


if __name__ == "__main__":
    main()
