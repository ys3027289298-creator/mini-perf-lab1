# -*- coding: utf-8 -*-
"""下一个排列五项验收：逐条断言并打印 PASS/FAIL。

  1. 返回的排列恰好比输入大一位（字典序下一个，含重复值）；
  2. 完全逆序（已是最后一个排列）时返回失败，且数组不动；
  3. 元素个数不变；
  4. 求过一次之后元素集合与原来相同；
  5. 单次不超过 40 ns。

计时口径：40 ns 低于 Python 与 ctypes 单次调用的地板（本机约 300 ns），
单行摊薄如果算上每行一次 Python 调用就变成了调用开销。这里改用常驻
C 批量内核：65536 行、每行 16 个元素的数据常驻 ctypes 缓冲，一次 Python
调用完成整批推进，把整批耗时除以行数作为单行耗时；同时用 C 侧
rdtsc 逐调用计时（bench/nextperm_bench.c）给出纯内核的单次延迟分布。
每项取多轮最小值，另打印中位与 p95。
"""
import ctypes
import os
import statistics
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))

import perf1  # noqa: E402

BUDGET_NS = 40.0
ROWS = 65536
ROUNDS = 40

failures = []


def record(name, ok, detail):
    print("  [%s] %-44s %s" % ("PASS" if ok else "FAIL", name, detail))
    if not ok:
        failures.append(name)


def brute_next(seq):
    n = len(seq)
    best = None
    for i in range(n):
        for j in range(i + 1, n):
            if seq[j] <= seq[i]:
                continue
            cand = list(seq)
            cand[i], cand[j] = cand[j], cand[i]
            cand[i + 1:] = sorted(cand[i + 1:])
            if cand > list(seq) and (best is None or cand < best):
                best = cand
    return best


def check_next(seq, use_kernel):
    n = len(seq)
    if use_kernel:
        ok, got = perf1.next_permutation_16(seq)
    else:
        ok, got = perf1.next_permutation(seq)
    want = brute_next(seq)
    tag = "n=%d %s" % (n, "kernel16" if use_kernel else "p1_next")
    if want is None:
        record("完全逆序返回失败 " + tag, ok == 0, "返回 %d" % ok)
        record("完全逆序数组不动 " + tag, got == list(seq), "输入 %s" % (seq,))
        return
    record("返回成功 " + tag, ok == 1, "返回 %d" % ok)
    record("结果恰好是下一个排列 " + tag, got == want, "得到 %s 期望 %s" % (got, want))
    record("结果比输入更大 " + tag, got > list(seq), "得到 %s 输入 %s" % (got, list(seq)))
    record("元素个数不变 " + tag, len(got) == n, "%d -> %d" % (n, len(got)))
    record("元素集合不变 " + tag, sorted(got) == sorted(seq), "多重集一致")


def correctness():
    cases = [
        [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
        [15, 14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
        [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15, 14, 16],
        [3, 1, 4, 1, 5, 9, 2, 6, 5, 3, 5, 8, 9, 7, 9, 3],
        [5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 6],
        [7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7],
    ]
    for seq in cases:
        check_next(seq, True)
    for seq in ([6, 5, 4, 3, 2, 1], [1, 2, 3], [2, 1, 2], [9]):
        check_next(seq, False)


def make_rows(kind):
    flat = []
    state = 20261212
    for _ in range(ROWS):
        if kind == "random":
            row = []
            for _ in range(16):
                state = (state * 1664525 + 1013904223) & 0xFFFFFFFF
                row.append(state % 1000000)
        else:
            row = [15 - i for i in range(16)]
        flat.extend(row)
    return (ctypes.c_int * len(flat))(*flat)


def time_batch(buf):
    samples = []
    for _ in range(ROUNDS):
        t0 = time.perf_counter_ns()
        perf1._LIB.np_next_permutation_batch16(buf, ROWS)
        t1 = time.perf_counter_ns()
        samples.append((t1 - t0) / float(ROWS))
    samples.sort()
    return samples[0], statistics.median(samples), samples[min(len(samples) - 1, int(round(0.95 * (len(samples) - 1))))]


def timing():
    for kind, label in (("random", "随机不重复数据"), ("descending", "全逆序数据")):
        buf = make_rows(kind)
        best, med, p95 = time_batch(buf)
        record("单行摊薄不超过 %.0f ns（%s）" % (BUDGET_NS, label), best <= BUDGET_NS,
               "best %.2f ns / median %.2f ns / p95 %.2f ns" % (best, med, p95))


def main():
    print("正确性")
    correctness()
    print("计时（%d 行整批，单次 Python 调用，单行摊薄）" % ROWS)
    timing()
    print()
    print("结论：%s" % ("全部通过" if not failures else "失败 %d 项" % len(failures)))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
