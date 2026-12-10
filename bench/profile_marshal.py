# -*- coding: utf-8 -*-
"""剖析洗牌路径的成本构成：封送进出、C 核心、Python 包装、旧朴素基线各占多少。

背景线索：事故采样发现“每打乱一个位置都重新取了与总条数同量级的随机步”，
且旧服务路径可能逐元素过封送。这里把各段拆开量（中位数 + 最小值），
所有计时共用同一份数据规模，便于判断 10us/10ms 预算该卡在哪一层。

用法：python3 -I bench/profile_marshal.py
"""
import ctypes
import os
import statistics
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))
import perf1  # noqa: E402


def bench_ns(fn, repeat):
    fn()  # warmup
    ts = []
    for _ in range(repeat):
        t0 = time.perf_counter_ns()
        fn()
        ts.append(time.perf_counter_ns() - t0)
    ts.sort()
    return ts


def report(name, ts):
    print(f"  {name:46s} med={statistics.median(ts) / 1000:9.2f} us  "
          f"min={ts[0] / 1000:9.2f} us")


def main():
    fast = perf1._LIB.p1_shuffle_fast
    old = perf1._LIB.p1_shuffle
    for n in (2000, 20000):
        data = [(i * 37) % 1000 for i in range(n)]
        rep = 300 if n <= 2000 else 60
        print(f"n = {n}")

        # 封送两段（旧的逐元素式构造/转回）
        report("marshal-in  (c_int*n)(*data)",
               bench_ns(lambda: (ctypes.c_int * n)(*data), rep))
        arr = (ctypes.c_int * n)(*data)
        report("marshal-out list(c_int_arr)", bench_ns(lambda: list(arr), rep))

        # array 批量构造与 array->list（新路径的两次批量封送载体）
        import array
        report("bulk-in  array('i', data)",
               bench_ns(lambda: array.array("i", data), rep))
        abuf = array.array("i", data)
        report("bulk-out list(array)", bench_ns(lambda: list(abuf), rep))

        # C 核心直连（预算口径）
        cbuf = (ctypes.c_int * n)()
        report("C fast p1_shuffle_fast（常驻缓冲）",
               bench_ns(lambda: fast(cbuf, n, 7), rep))
        # 旧朴素基线（每位置 [0,n) 全量取步）
        obuf = (ctypes.c_int * n)(*data)
        report("C old  p1_shuffle（朴素全量步）",
               bench_ns(lambda: old(obuf, n, 7), rep))

        # Python 包装：零拷贝 array 路径与 list->list 便捷路径
        sh = perf1.BatchShuffler(initial=n)
        buf = array.array("i", data)
        report("py  BatchShuffler.shuffle_buffer",
               bench_ns(lambda: sh.shuffle_buffer(buf, 7), rep))
        report("py  perf1.shuffle(list->list 两次封送)",
               bench_ns(lambda: perf1.shuffle(data, 7), max(20, rep // 5)))

        # 系统参照
        import random
        rng = random.Random(7)
        tmp = data[:]
        report("py  random.Random(7).shuffle",
               bench_ns(lambda: (tmp.__setitem__(slice(None), data), rng.shuffle(tmp)),
                        rep))
        print()


if __name__ == "__main__":
    main()
