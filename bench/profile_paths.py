# -*- coding: utf-8 -*-
"""候选封送路径对比：目标是每批最多两次 C 级批量封送，不逐条转 Python 对象。"""
import array
import ctypes
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1

_LIB = perf1._LIB
_libc = ctypes.CDLL(None)
_libc.memmove.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
_libc.memmove.restype = ctypes.c_void_p


def bench_ns(fn, repeat):
    fn()
    ts = []
    for _ in range(repeat):
        t0 = time.perf_counter_ns()
        fn()
        ts.append(time.perf_counter_ns() - t0)
    return sorted(ts)


def report(name, ts):
    print(f"  {name:42s} med={statistics.median(ts)/1000:9.2f} us  min={ts[0]/1000:9.2f} us")


def main():
    for n in (2000, 20000):
        data = [(i * 37) % 1000 for i in range(n)]
        rep = 300 if n <= 2000 else 80
        print(f"n = {n}")

        # 旧路径：逐条构造 + 逐条转回
        report("old: (c_int*n)(*data)", bench_ns(lambda: (ctypes.c_int * n)(*data), rep))
        old = (ctypes.c_int * n)(*data)
        report("old: list(ctypes_arr)", bench_ns(lambda: list(old), rep))

        # 路径 A：array 模块 C 级批量构造
        report("A: array('i', data) bulk", bench_ns(lambda: array.array("i", data), rep))

        # 路径 B：复用预分配 array，memmove 不进 Python 对象
        buf = array.array("i", [0]) * n
        addr = buf.buffer_info()[0]
        nbytes = n * 4
        src = array.array("i", data)
        src_addr = src.buffer_info()[0]
        report("B: memmove array->array (reused buf)",
               bench_ns(lambda: _libc.memmove(addr, src_addr, nbytes), rep))

        # 路径 C：ctypes 预分配数组 + memmove（对比 B）
        cbuf = (ctypes.c_int * n)()
        report("C: memmove array->ctypes (reused)",
               bench_ns(lambda: _libc.memmove(ctypes.addressof(cbuf), src_addr, nbytes), rep))

        # 路径 D：list -> 复用 array 的 C 级批量写入（array 本身是结果，零出封送）
        def array_reuse_write():
            b = array.array("i", data)  # 模拟调用方持有 array
            return b
        report("D: array from list (caller-held)", bench_ns(array_reuse_write, rep))

        # 零拷贝排序：直接把 array 的地址给 C，原地排，array 即结果
        _LIB.p1_insertion_sort.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_size_t]
        src2 = array.array("i", data)
        b0 = array.array("i", data)
        def call_only():
            ad, _ = b0.buffer_info()
            _LIB.p1_insertion_sort(ctypes.cast(ad, ctypes.POINTER(ctypes.c_int)), n)
            b0[:] = src2  # 复位，保证每次同输入（array->array 是 C 级批量拷贝）
        report("E: FFI call + buffer_info (in place)", bench_ns(call_only, rep))

        # 出封送候选：array -> list（若调用方坚持要 list）
        b = array.array("i", data)
        report("F: array->list if caller needs list", bench_ns(lambda: list(b), rep))
        print()


if __name__ == "__main__":
    main()
