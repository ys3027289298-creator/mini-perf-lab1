# -*- coding: utf-8 -*-
"""基线对照：快内核（集合语义）vs 朴素多重集版，9M × 2 同机计时。"""
import array
import ctypes
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1

N = 9_000_000


def build_disjoint():
    a = array.array("i", (i * 2 for i in range(N)))
    b = array.array("i", (i * 2 + 1 for i in range(N)))
    return a, b


def build_overlap():
    a = array.array("i", range(N))
    shared = N * 7 // 10
    b = array.array("i", list(range(shared)) + [i + N for i in range(shared, N)])
    return a, b


def build_dup_overlap():
    """复刻采样场景：a 每值两份，b 拿走 70% 不同值 —— 朴素版输出翻倍。"""
    half = N // 2
    a = array.array("i")
    for i in range(half):
        a.append(i)
        a.append(i)
    b = array.array("i", range(half * 7 // 10))
    return a, b


def time_fast(a, b, buf, reps=7):
    perf1.diff_sorted_buffer(a, b, out=buf)       # 预热：首次缺页不计入
    best = float("inf")
    r = 0
    for _ in range(reps):
        t0 = time.perf_counter()
        _, r = perf1.diff_sorted_buffer(a, b, out=buf)
        best = min(best, (time.perf_counter() - t0) * 1e3)
    return best, r


def main():
    print(f"N = {N} 每条序列，out 容量按两条长度之和 = {2 * N} 分配")
    buf = (ctypes.c_int * (2 * N))()
    for name, build in (("完全不重叠", build_disjoint),
                        ("七成重叠（无重复）", build_overlap),
                        ("七成重叠（a 每值两份）", build_dup_overlap)):
        a, b = build()
        fast_ms, fn_ = time_fast(a, b, buf)
        # list 路径走完整封送，用来量化封送成本
        la, lb = list(a), list(b)
        t0 = time.perf_counter()
        rl = perf1.diff_sorted(la, lb)
        list_ms = (time.perf_counter() - t0) * 1e3
        naive = perf1.diff_sorted_naive(la, lb)
        dup = len(naive) - len(set(naive))
        print(f"\n{name}:")
        print(f"  快内核(array 零拷贝, 复用缓冲) {fast_ms:7.2f} ms  输出 {fn_:>9d} 条")
        print(f"  快内核(list 封送, 单次)       {list_ms:7.2f} ms  输出 {len(rl):>9d} 条")
        note = f"含 {dup} 条重复 -> 集合语义错误" if dup else "无重复，此场景与集合语义恰好一致"
        print(f"  朴素多重集基线(单次)          输出 {len(naive):>9d} 条，{note}")
        print(f"  规则5(<=43ms): {'PASS' if fast_ms <= 43 else 'FAIL'}")


if __name__ == "__main__":
    main()
