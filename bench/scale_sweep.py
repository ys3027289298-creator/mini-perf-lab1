# -*- coding: utf-8 -*-
"""规模扫描：复现题述“8000 条 14ms、16000 条 56ms”的 O(n^2) 旧路径，
并对照新的 p1_fast_sort（零堆分配 AF 基数）在同样规模下的耗时。

旧路径走 ctypes list 包装（每次新建 c_int 数组 + 转回 list），
与题述采样口径一致；新路径同时给出“零拷贝缓冲纯排序”口径。
"""
import ctypes
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1  # noqa: E402


def timed_list(fn, data, repeats=5):
    ts = []
    for _ in range(repeats):
        t0 = time.perf_counter_ns()
        fn(data)
        ts.append(time.perf_counter_ns() - t0)
    ts.sort()
    return ts[0] / 1e6, statistics.median(ts) / 1e6


def timed_buffer(data, repeats=15):
    lib = perf1._LIB
    fn = lib.p1_fast_sort
    fn.argtypes = [perf1._I, perf1._SZ]
    fn.restype = None
    n = len(data)
    base = (ctypes.c_int * n)(*data)
    work = (ctypes.c_int * n)()
    nb = n * ctypes.sizeof(ctypes.c_int)
    for _ in range(3):
        ctypes.memmove(work, base, nb)
        fn(work, n)
    ts = []
    for _ in range(repeats):
        ctypes.memmove(work, base, nb)
        t0 = time.perf_counter_ns()
        fn(work, n)
        ts.append(time.perf_counter_ns() - t0)
    ts.sort()
    return ts[0] / 1e3, statistics.median(ts) / 1e3  # us


def main():
    print(f"{'n':>8} | {'bubble 旧路径 min/med (ms)':>28} | {'fast list  min/med (ms)':>26} | "
          f"{'fast 缓冲 med (us)':>18}")
    for n in (8000, 16000, 32000):
        data = [((i * 1103515245 + 12345) % 200001) - 100000 for i in range(n)]
        b_min, b_med = timed_list(lambda d: perf1.sort("bubble", d), data, repeats=3)
        f_min, f_med = timed_list(lambda d: perf1.fast_sort(d), data, repeats=5)
        buf_med = timed_buffer(data)[1]
        ratio = b_med / max(f_med, 1e-9)
        print(f"{n:>8} | {b_min:>12.2f} / {b_med:>12.2f}        | "
              f"{f_min:>11.3f} / {f_med:>11.3f}      | {buf_med:>18.2f}   旧/新list={ratio:,.0f}x")
    print("\n旧 bubble 随 n 翻倍耗时约 x4（O(n^2)）；fast 路径近线性且远低于预算。")


if __name__ == "__main__":
    main()
