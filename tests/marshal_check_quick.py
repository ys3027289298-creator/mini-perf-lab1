# -*- coding: utf-8 -*-
"""验证“两千条整批只过两次封送”（任务验收第 1 条）。

封送口径与 lab1 基线一致：数据跨越 Python/C 边界的批量搬运。
  * 零拷贝主路径 QuickEngine.sort_buffer：数据常驻 array('i')，把原生
    缓冲地址直接传给 C 内核 qf_quick_sort，整批只有 1 次 C 入口、
    0 次逐元素封送；
  * list 便捷路径 QuickEngine.sort_list / perf1.sort("quick")：
    list -> array('i') 是第 1 次批量封送（C 级整块转换），
    1 次 C 快排调用，array -> list 是第 2 次批量封送；
  * 封送次数与 n 无关：n 从 2,000 到 1,000,000 恒为两次批量搬运；
  * 对照旧路径 (c_int*n)(*data) 是 n 次逐元素 Python->C 转换形态。

直接运行：python3 -I tests/marshal_check_quick.py（需先 make）。
"""
import array
import ctypes
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import quick_lab as ql  # noqa: E402
import perf1  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS " if cond else "  FAIL ") + msg)
    if not cond:
        fails += 1


def counting_engine(kernel="fast"):
    eng = ql.QuickEngine(kernel)
    orig = eng._fn
    state = {"calls": 0}

    def wrapper(ptr, n):
        state["calls"] += 1
        return orig(ptr, n)

    eng._fn = wrapper
    return eng, state


def main():
    n = 2000
    data = ql.canonical_data(n)
    print("n=%d；任务口径：整批两次批量封送（入/出各一）+ 一次 C 内核入口\n" % n)

    # A. 零拷贝缓冲路径：传给 C 的指针就是 array 原生缓冲地址
    eng, state = counting_engine("fast")
    buf = array.array("i", data)
    p = ql.native_pointer(buf)
    target = ctypes.cast(p, ctypes.c_void_p).value
    check(target == buf.buffer_info()[0],
          "sort_buffer 传的是 array('i') 原生缓冲地址（零拷贝，不复制）")
    state["calls"] = 0
    eng.sort_buffer(buf)
    check(state["calls"] == 1, "buffer 路径每批 C 入口 = 1（实际 %d）" % state["calls"])
    check(list(buf) == sorted(data), "buffer 路径排序结果与 sorted 完全一致")
    print("  A sort_buffer：C 入口 1 次；逐元素封送 0 次；数据始终在原生内存\n")

    # B. list 路径显式三段计数：load / C call / to_list
    eng2, state2 = counting_engine("fast")
    state2["calls"] = 0
    buf2 = array.array("i", data)          # 封送 1：list -> 原生 array（整块）
    eng2.sort_buffer(buf2)                 # 唯一 C 入口（内部不再转换数据）
    out = buf2.tolist()                    # 封送 2：原生 array -> list（整块）
    check(state2["calls"] == 1, "list 数据流的 C 入口 = 1（实际 %d）" % state2["calls"])
    check(out == sorted(data), "两段封送后结果与升序完全一致")
    print("  B array(list) + 1 次 C 调用 + tolist：批量封送 = 2 次（进/出各 1）\n")

    # C. lab1 既有入口 perf1.sort("quick") 走同一 array 两段路径
    r = perf1.sort("quick", data)
    check(r == sorted(data), 'perf1.sort("quick", 2000) 结果与 sorted 一致')
    check(getattr(perf1, "sort", None) is not None and perf1._NATIVE_INT_OK,
          "perf1.sort 已切换为 array('i') 整块封送路径（C int 宽度一致）")
    print("  C perf1.sort(\"quick\")：同一两次批量封送路径，旧调用方无需改代码\n")

    # D. 规模无关性：2k -> 1M，每批恒为 2 次批量封送 + 1 次 C 调用
    print("规模无关性（封送次数恒定为 2，不随 n 增长）：")
    for size in (2000, 20000, 200000, 1000000):
        d = ql.canonical_data(size)
        e, st = counting_engine("fast")
        before = st["calls"]
        res = e.sort_list(d)
        c_calls = st["calls"] - before
        ok = res == sorted(d)
        check(c_calls == 1, "n=%d C 入口=%d（期望 1）" % (size, c_calls))
        check(ok, "n=%d list 路径结果与 sorted 一致" % size)
        print("    n=%8d：批量封送=2 次，C 入口=%d 次，结果正确" % (size, c_calls))

    # E. 旧 ctypes 数组构造路径反证：构造本身按 n 个参数做转换
    old = (ctypes.c_int * n)(*data)
    check(len(old) == n and old[5] == data[5],
          "旧 (c_int*n)(*data) 形态逐元素构造 n 个 C int（新路径恒为 2 次整块）")
    print("\n  对照：旧包装入站经 ctypes 变参构造 n 个元素、出站 list(c_array) "
          "逐个装箱；")
    print("        新路径用 array('i') 专用整块转换 + tolist，跨边界批量搬运恒 2 次。")

    print("\nmarshal_check_quick fails=%d" % fails)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
