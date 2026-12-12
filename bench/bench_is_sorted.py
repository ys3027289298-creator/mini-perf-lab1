# -*- coding: utf-8 -*-
"""bench_is_sorted.py —— p1_is_sorted 任务书五样判据的 Python/ctypes 验收。

以 python3 -I bench/bench_is_sorted.py 运行（脚本自行把 ../python 加入
sys.path；-I 下不依赖 PYTHONPATH）。

与评测方最可能的用法一致：构造 24,000,000 个 C int 的连续缓冲
（array('i')，经 ctypes 零拷贝视图传入），计时区间内只有一次
lib.p1_is_sorted 调用，不含任何 Python 侧逐元素处理或封送构造。

五样（缺一不可）：
  乱序 -> 0；升序 -> 1；全相等 -> 1；单元素 -> 1；
  2400 万个数判一遍 best-of-21 <= 9 ms（硬门禁）。

环境变量：IS_SORTED_N（默认 24000000）、IS_SORTED_REPS（默认 21）。
"""
import ctypes
import os
import sys
import time
from array import array

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "python"))

import perf1  # noqa: E402  （加载 build/plain/libperf1.so，缺失则报错）

N = int(os.environ.get("IS_SORTED_N", "24000000"))
REPS = int(os.environ.get("IS_SORTED_REPS", "21"))
BUDGET_MS = 9.0

lib = perf1._LIB
lib.p1_is_sorted.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_size_t]
lib.p1_is_sorted.restype = ctypes.c_int


def as_cint_view(a):
    """array('i') -> 共享同一块内存的 c_int 数组视图（零拷贝）。"""
    return (ctypes.c_int * len(a)).from_buffer(a)


def call(a):
    return lib.p1_is_sorted(as_cint_view(a), len(a))


def time_call(a, reps):
    view = as_cint_view(a)
    for _ in range(3):  # 预热
        lib.p1_is_sorted(view, len(a))
    samples = []
    ret = 0
    for _ in range(reps):
        t0 = time.perf_counter()
        ret = lib.p1_is_sorted(view, len(a))
        samples.append((time.perf_counter() - t0) * 1e3)
    samples.sort()
    return samples[0], samples[len(samples) // 2], samples[-1], ret


fails = 0


def check(name, got, want):
    global fails
    ok = (got == want)
    if not ok:
        fails += 1
    print("  [%s] %-28s got=%s want=%s" % ("ok" if ok else "FAIL", name, got, want))
    return ok


def main():
    print("== p1_is_sorted Python/ctypes 验收：N=%d reps=%d budget=%.1fms =="
          % (N, REPS, BUDGET_MS))
    print("   lib = %s" % getattr(lib, "_name", lib))

    # ---- 任务书第 4 条：只有一个数（顺带空序列） ----
    check("single element", perf1.is_sorted([42]), 1)
    check("empty", perf1.is_sorted([]), 1)
    check("wrapper ctypes array", perf1.is_sorted((ctypes.c_int * 1)(7)), 1)

    # ---- 小规模四样语义 ----
    check("ascending small", perf1.is_sorted([1, 2, 3, 4, 5]), 1)
    check("all equal small", perf1.is_sorted([7, 7, 7, 7]), 1)
    check("disorder small", perf1.is_sorted([3, 1, 2]), 0)

    # ---- 24M：升序 ----
    print("  构造升序缓冲 array('i', range(%d)) ..." % N, flush=True)
    a = array("i", range(N))
    check("24M ascending", call(a), 1)
    best, med, worst, _ = time_call(a, REPS)
    print("  %-14s best=%6.3f ms median=%6.3f ms worst=%6.3f ms | 带宽 best %.1f GB/s"
          % ("ascending", best, med, worst, N * 4 / (best * 1e-3) / 1e9))
    gate = best <= BUDGET_MS
    print("  [GATE %s] ascending best %.3fms %s %.1fms（余量 %.1fx）"
          % ("PASS" if gate else "FAIL", best, "<=" if gate else ">",
             BUDGET_MS, BUDGET_MS / best if best > 0 else 0))

    # ---- 24M：全部相同 ----
    e = array("i", [7]) * N
    check("24M all equal", call(e), 1)
    best_e, med_e, _, _ = time_call(e, REPS)
    print("  %-14s best=%6.3f ms median=%6.3f ms" % ("all_equal", best_e, med_e))
    del e

    # ---- 24M：乱序在开头（复用升序缓冲，只改前两个） ----
    a[0] = N + 100
    a[1] = -1
    check("24M head disorder", call(a), 0)
    best_h, med_h, _, _ = time_call(a, REPS)
    print("  %-14s best=%6.3f ms median=%6.3f ms（首个块即退出）" %
          ("head_bad", best_h, med_h))

    # ---- 24M：乱序在中间 ----
    a[0] = 0
    a[1] = 1
    a[N // 2] = N + 1
    a[N // 2 + 1] = 0
    check("24M mid disorder", call(a), 0)
    best_m, med_m, _, _ = time_call(a, REPS)
    print("  %-14s best=%6.3f ms median=%6.3f ms" % ("mid_bad", best_m, med_m))

    # ---- 24M：乱序在末尾 ----
    a[N // 2] = N // 2
    a[N // 2 + 1] = N // 2 + 1
    a[N - 2] = N + 1
    a[N - 1] = -1
    check("24M tail disorder", call(a), 0)
    best_t, med_t, _, _ = time_call(a, REPS)
    print("  %-14s best=%6.3f ms median=%6.3f ms" % ("tail_bad", best_t, med_t))

    # ---- 可选：numpy int32 随机序列对拍 ----
    try:
        import numpy as np
        rng = np.random.default_rng(20261212)
        r = rng.integers(-1_000_000, 1_000_000, size=N, dtype=np.int32)
        want = bool(np.all(r[1:] >= r[:-1]))
        got = lib.p1_is_sorted(r.ctypes.data_as(ctypes.POINTER(ctypes.c_int)), N)
        check("24M numpy random vs np.all", int(got), int(want))
    except ImportError:
        print("  [skip] numpy 不可用，跳过 numpy 随机对拍")
    except Exception as exc:  # noqa: BLE001
        print("  [warn] numpy 对拍异常: %r" % exc)

    print("\n== Python 验收结论：正确性 fails=%d；9ms 门禁 %s =="
          % (fails, "PASS" if gate and fails == 0 else "FAIL"))
    if fails:
        return 1
    return 0 if gate else 2


if __name__ == "__main__":
    sys.exit(main())
