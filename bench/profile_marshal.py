# -*- coding: utf-8 -*-
"""剖析：封送进出、C 内排序、系统 sorted 三段拆开量。

用 perf_counter_ns 对同一份数据反复计时，中位数 + 最小值都打出来，
避免单次抖动。所有阶段共用同一份 Python list，保证数据一致。
"""
import ctypes
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1

_LIB = perf1._LIB


def bench_ns(fn, repeat):
    """跑 repeat 次，返回每次耗时(ns)列表（含一次预热）。"""
    fn()  # warmup
    ts = []
    for _ in range(repeat):
        t0 = time.perf_counter_ns()
        fn()
        ts.append(time.perf_counter_ns() - t0)
    return ts


def report(name, ts):
    ts = sorted(ts)
    print(f"  {name:34s} med={statistics.median(ts)/1000:9.2f} us  "
          f"min={ts[0]/1000:9.2f} us")


def main():
    for n in (2000, 20000):
        data = [(i * 37) % 1000 for i in range(n)]
        rep = 200 if n <= 2000 else 50
        print(f"n = {n}")

        # 1) 进封送：Python list -> ctypes 数组
        def marshal_in():
            return (ctypes.c_int * n)(*data)
        report("marshal-in  (c_int*n)(*data)", bench_ns(marshal_in, rep))

        # 2) 出封送：ctypes 数组 -> Python list
        a = (ctypes.c_int * n)(*data)
        report("marshal-out list(a)", bench_ns(lambda: list(a), rep))

        # 3) 进出合计（不含排序）
        def both():
            b = (ctypes.c_int * n)(*data)
            return list(b)
        report("marshal in+out (no sort)", bench_ns(both, rep))

        # 4) C 内：insertion（基线里最快的 O(n^2) 之一）与堆排
        for kind in ("insertion", "heap", "merge", "quick"):
            fn = getattr(_LIB, "p1_%s_sort" % kind)
            def c_only(fn=fn):
                b = (ctypes.c_int * n)(*data)
                t0 = time.perf_counter_ns()
                fn(b, n)
                dt = time.perf_counter_ns() - t0
                return dt
            dts = [c_only() for _ in range(rep)]
            report(f"C-only p1_{kind}_sort", sorted(dts))

        # 5) 完整 Python 包装路径
        report("full wrapper perf1.sort(insertion)",
               bench_ns(lambda: perf1.sort("insertion", data), rep))

        # 6) 系统自带
        report("builtin sorted(data)", bench_ns(lambda: sorted(data), rep))
        report("list.sort (in place)", bench_ns(lambda: data[:].sort, rep))
        print()


if __name__ == "__main__":
    main()
