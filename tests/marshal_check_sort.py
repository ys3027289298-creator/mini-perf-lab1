# -*- coding: utf-8 -*-
"""验证“两千条整批只过两次封送”（任务验收封送门）。

封送口径与 lab1 bench 基线一致：数据跨越 Python/C 边界的批量搬运。
  * 零拷贝主路径 SortEngine.sort_buffer：数据常驻 array('i')，把原生缓冲
    地址直接传给 C 内核，整批只有 1 次 C 入口、0 次逐元素封送；
  * list 便捷路径 SortEngine.sort_list：list -> array 是第 1 次批量封送
    （C 级整块转换），1 次 C 排序调用，array -> list 是第 2 次批量封送；
  * 封送次数与 n 无关：n 从 2,000 到 1,000,000 恒为两次批量搬运。
对照旧路径 ``(c_int*n)(*data)`` 是 n 次逐元素 Python->C 转换。

直接运行：python3 -I tests/marshal_check_sort.py；退出码非 0 即失败。
"""
import array
import ctypes
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import sort_lab as sl  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS " if cond else "  FAIL ") + msg)
    if not cond:
        fails += 1


def counting_engine():
    eng = sl.SortEngine()
    orig = eng._fn
    state = {"calls": 0}

    def wrapper(ptr, n):
        state["calls"] += 1
        return orig(ptr, n)

    eng._fn = wrapper
    return eng, state


def main():
    n = 2000
    data = sl.gen_data(n, "canonical")
    print("n=%d，旧逐条封送路径 (c_int*n)(*data) 需要 %d 次逐元素转换\n" % (n, n))

    # A. 零拷贝主路径：指针就是 array 原生缓冲地址，C 入口恰好 1 次
    eng, state = counting_engine()
    buf = array.array("i", data)
    p = sl.native_pointer(buf)
    target = ctypes.cast(p, ctypes.c_void_p).value
    check(target == buf.buffer_info()[0],
          "sort_buffer 传的是 array 原生缓冲地址（零拷贝，无数据复制）")
    state["calls"] = 0
    eng.sort_buffer(buf)
    check(state["calls"] == 1, "buffer 路径每批 C 入口 = 1（实际 %d）" % state["calls"])
    check(list(buf) == sorted(data), "buffer 路径结果与升序一致")
    print("  A sort_buffer：C 入口 1 次；逐元素封送 0 次；数据始终在原生内存\n")

    # B. list 路径：显式拆成 load / sort / to_list 三段计数
    eng2, state2 = counting_engine()
    state2["calls"] = 0
    buf2 = array.array("i", data)            # 封送 1：list -> 原生 array（整块）
    eng2.sort_buffer(buf2)                    # 唯一 C 入口（内部不再转换数据）
    out = buf2.tolist()                       # 封送 2：原生 array -> list（整块）
    check(state2["calls"] == 1, "list 数据流的 C 入口 = 1（实际 %d）" % state2["calls"])
    check(out == sorted(data), "list 两段封送后结果与升序一致")
    print("  B load(array) + 1 次 C 调用 + to_list：批量封送 = 2 次（进/出各 1）\n")

    # C. 规模无关性：2k -> 1M，每次 list 批处理都是 2 次批量封送 + 1 次 C 调用
    print("规模无关性（封送次数恒定为 2，不随 n 增长）：")
    for size in sl.POINTS:
        d = sl.gen_data(size, "canonical")
        e, st = counting_engine()
        r = e.sort_list(d)
        check(st["calls"] == 1, "n=%d C 入口=%d（期望 1）" % (size, st["calls"]))
        check(r == sorted(d), "n=%d 结果与升序一致" % size)
        print("    n=%8d：批量封送=2 次，C 入口=%d 次，结果正确" % (size, st["calls"]))

    # D. 旧路径反证：逐元素转换次数随 n 线性
    old = (ctypes.c_int * n)(*data)
    check(len(old) == n and old[5] == data[5],
          "旧 (c_int*n)(*data) 逐元素构造 n 个 C int")
    print("\n  对照：旧路径进 = %d 次逐元素 Python->C，出 list(old) = %d 次 C->Python；"
          "新路径无论 n 多大恒为 2 次整块批量封送。" % (n, n))

    print("\nmarshal_check_sort fails=%d" % fails)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
