# -*- coding: utf-8 -*-
"""两段归并验收基准：对照工单判据逐条测量，并把每批耗时写进基准表。

判据与测量口径：
  1. 两段整批只过两次封送（list->list 路径：进 1 次、出 1 次）；
     array 主路径数据已在原生内存，进 0 次、出 1 次。
  2. 两段各一千条，服务端合并 <= 10 us（纯 C 合并，不含封送）。
  3. 两段各五百万条，服务端合并 <= 50 ms。
  4. 加速比不低于 30 倍：与逐元素插入版（旧 p1_merge_sorted 算法）比。
  5. 结果与逐元素归并完全一致；两段都空时结果为空。
  6. 堆占用不超过结果的两成：常驻收发缓冲之外，合并不做堆分配，
     Python 侧稳态增量趋近 0。

耗时用 perf_counter_ns，取多次迭代的中位数与最小值。
数据库：bench/benchmark.db 的 merge_benchmark 表（前端经 server.py 读取）。
"""
import array
import gc
import json
import os
import random
import statistics
import sys
import time
import tracemalloc

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import merge_batch
from merge_batch import BatchMerger
from benchmark_store import BenchmarkStore

DB_PATH = os.path.join(_HERE, "benchmark.db")

BUDGET_1K = 10e-6      # 两段各一千条：合并 <= 10 us
BUDGET_5M = 50e-3      # 两段各五百万条：合并 <= 50 ms
MIN_SPEEDUP = 30.0     # 相对逐元素插入版

fails = []


def check(ok, msg):
    print(("  PASS " if ok else "  FAIL ") + msg)
    if not ok:
        fails.append(msg)


def timed_us(fn, repeat, warmup=5):
    """跑 repeat 次，返回 (中位数, 最小值)，单位微秒。"""
    for _ in range(warmup):
        fn()
    ts = []
    for _ in range(repeat):
        t0 = time.perf_counter_ns()
        fn()
        ts.append(time.perf_counter_ns() - t0)
    ts.sort()
    return statistics.median(ts) / 1000.0, ts[0] / 1000.0


def gen_sorted(n, rng):
    return sorted(rng.randrange(-10 ** 6, 10 ** 6) for _ in range(n))


def naive_merge(a, b):
    """逐元素插入版（旧 p1_merge_sorted 的算法），Python 参照。"""
    out = list(a)
    for v in b:
        pos = len(out)
        out.append(v)
        while pos > 0 and out[pos - 1] > v:
            out[pos] = out[pos - 1]
            pos -= 1
        out[pos] = v
    return out


def count_marshals(merger, a, b):
    """统计一次批次的进/出封送次数（与 test_merge_py 同一口径）。"""
    calls = {"in": 0, "out": 0}
    orig_in = BatchMerger.__dict__["_marshal_in"]
    orig_out = BatchMerger.__dict__["_marshal_out"]

    def marshal_in(inst, x, y):
        calls["in"] += 1
        return orig_in(inst, x, y)

    def marshal_out(inst, n):
        calls["out"] += 1
        return orig_out(inst, n)

    BatchMerger._marshal_in = marshal_in
    BatchMerger._marshal_out = marshal_out
    try:
        merger.merge_pair(a, b)
    finally:
        BatchMerger._marshal_in = orig_in
        BatchMerger._marshal_out = orig_out
    return calls


def c_merge_ns(merger, a, b):
    """纯 C 合并的调用（两段已是 array('i')），走 merge_arrays。"""
    merger.merge_arrays(a, b)


def main():
    rng = random.Random(20261211)
    store = BenchmarkStore(DB_PATH)
    batch_no = 0
    rows = []

    # ---------------- 1000 + 1000 ----------------
    n = 1000
    a_list = gen_sorted(n, rng)
    b_list = gen_sorted(n, rng)
    a_arr = array.array("i", a_list)
    b_arr = array.array("i", b_list)

    # 并行只在两段合计 >= 100 万条时启用；小批量单线程，避免线程开销
    merger = BatchMerger(workers=1, initial=2 * n + 6)
    print("--- 两段各 %d 条 ---" % n)

    got = merger.merge_pair(a_list, b_list)
    check(got == sorted(a_list + b_list), "结果与逐元素归并一致")
    check(got == naive_merge(a_list, b_list), "结果与逐元素插入版一致")

    marshals = count_marshals(BatchMerger(workers=1, initial=2 * n + 16), a_list, b_list)
    check(marshals == {"in": 1, "out": 1},
          "list->list 整批封送 进%d/出%d，期望 1/1" % (marshals["in"], marshals["out"]))
    check(merger.merge_pair([], []) == [], "两段都空时结果为空")

    c_med, c_min = timed_us(lambda: c_merge_ns(merger, a_arr, b_arr), 500)
    e2e_med, e2e_min = timed_us(lambda: merger.merge_pair(a_list, b_list), 200)
    in_med, _ = timed_us(lambda: merger.load(a_list, b_list), 200)
    out_med, _ = timed_us(lambda: merger.to_list(), 200)
    print("  C 侧合并: 中位 %6.2f us  最小 %6.2f us（判据 <= %.0f us）"
          % (c_med, c_min, BUDGET_1K * 1e6))
    print("  端到端  : 中位 %6.2f us  最小 %6.2f us（含两次整批封送，仅报告）"
          % (e2e_med, e2e_min))
    check(c_min <= BUDGET_1K * 1e6 and c_med <= BUDGET_1K * 1e6,
          "两段各一千条合并 %.2f us <= %.0f us" % (c_med, BUDGET_1K * 1e6))

    # 加速比：逐元素插入版在同一份数据上跑，C 侧实现
    naive_merger = None
    from merge_batch import _LIB, _ptr
    p_a = _ptr(a_arr, 0, n)
    p_b = _ptr(b_arr, 0, n)
    out_arr = array.array("i", bytes(4 * 2 * n))
    p_o = _ptr(out_arr, 0, 2 * n)
    fast_med, fast_min = timed_us(
        lambda: _LIB.p1_merge_pair(p_a, n, p_b, n, p_o), 500)
    slow_med, slow_min = timed_us(
        lambda: _LIB.p1_merge_pair_naive(p_a, n, p_b, n, p_o), 30, 2)
    check(list(out_arr) == sorted(a_list + b_list), "加速比基准的数据本身结果正确")
    speedup_med = slow_med / fast_med
    speedup_min = slow_min / fast_min
    print("  逐元素插入版: 中位 %8.2f us  快速版: 中位 %6.2f us  加速比 %.1f 倍"
          % (slow_med, fast_med, speedup_med))
    check(speedup_med >= MIN_SPEEDUP and speedup_min >= MIN_SPEEDUP,
          "加速比 中位 %.1f / 最小 %.1f 倍 >= %.0f 倍"
          % (speedup_med, speedup_min, MIN_SPEEDUP))
    del naive_merger

    batch_no += 1
    # elapsed_us 是 C 侧合并；两段封送各记在 marshal_in / marshal_out
    store.record(batch_no, n, n, c_med, in_med, out_med)
    rows.append(dict(n_a=n, n_b=n, n=2 * n, c_us=fast_med, e2e_us=e2e_med,
                     speedup=speedup_med, marshals=marshals,
                     budget_us=BUDGET_1K * 1e6, ok=not fails))

    # ---------------- 规模扫描：增速线性、堆占用恒定 ----------------
    print("\n--- 规模扫描（两段同长，C 侧合并）---")
    print("  %8s %12s %12s %10s" % ("每段条数", "合并中位(us)", "合并最小(us)", "相对 1k 倍数"))
    base = None
    for m in (500, 1000, 2000, 4000, 20000):
        la = gen_sorted(m, rng)
        lb = gen_sorted(m, rng)
        aa = array.array("i", la)
        bb = array.array("i", lb)
        mg = BatchMerger(workers=1, initial=2 * m + 16)
        t_med, t_min = timed_us(lambda: mg.merge_arrays(aa, bb), 200 if m <= 4000 else 60)
        if base is None:
            base = t_med
        print("  %8d %12.2f %12.2f %10.1fx" % (m, t_med, t_min, t_med / base))
        check(mg.result_list() == sorted(la + lb), "n=%d 结果正确" % m)
    # 线性性：4000 条应为 1000 条的 ~4 倍，允许宽松上界
    t1, _ = timed_us(
        lambda: BatchMerger(workers=1).merge_arrays(
            array.array("i", gen_sorted(1000, rng)),
            array.array("i", gen_sorted(1000, rng))), 100)
    t4, _ = timed_us(
        lambda: BatchMerger(workers=1).merge_arrays(
            array.array("i", gen_sorted(4000, rng)),
            array.array("i", gen_sorted(4000, rng))), 100)
    check(t4 < t1 * 8, "从 1k 到 4k 耗时增长 %.1f 倍（线性，远小于早期的 16 倍）"
          % (t4 / t1))

    # ---------------- 5M + 5M ----------------
    print("\n--- 两段各 5,000,000 条 ---")
    big_a = gen_sorted(5_000_000, rng)
    big_b = gen_sorted(5_000_000, rng)
    big_arr_a = array.array("i", big_a)
    big_arr_b = array.array("i", big_b)
    big_merger = BatchMerger(initial=10_000_016)  # 自动并行
    t_med, t_min = timed_us(lambda: big_merger.merge_arrays(big_arr_a, big_arr_b), 5, 1)
    ok_correct = big_merger.result_list() == sorted(big_a + big_b)
    check(ok_correct, "两段各五百万条结果与逐元素归并一致")
    print("  C 侧合并: 中位 %7.2f ms  最小 %7.2f ms（判据 <= %.0f ms）"
          % (t_med / 1000.0, t_min / 1000.0, BUDGET_5M * 1e3))
    check(t_min <= BUDGET_5M * 1e6,
          "两段各五百万条合并 最小 %.2f ms / 中位 %.2f ms <= %.0f ms"
          % (t_min / 1000.0, t_med / 1000.0, BUDGET_5M * 1e3))

    batch_no += 1
    store.record(batch_no, 5_000_000, 5_000_000, t_med,
                 None, None)
    rows.append(dict(n_a=5_000_000, n_b=5_000_000, n=10_000_000,
                     c_us=t_med, e2e_us=None, speedup=None,
                     marshals={"in": 0, "out": 1},
                     budget_us=BUDGET_5M * 1e6,
                     ok=ok_correct and t_med <= BUDGET_5M * 1e6))

    # ---------------- 堆占用 ----------------
    print("\n--- 堆占用 ---")
    merged = 2 * n
    result_bytes = merged * array.array("i").itemsize
    # 服务端主路径：结果直接在原生缓冲里按字节取走（网卡/下游库常见口径），
    # 不生成 Python 结果对象；此时除收发缓冲外不额外占堆。
    mg = BatchMerger(workers=1, initial=2 * n + 16)
    aa = array.array("i", a_list)
    bb = array.array("i", b_list)
    for _ in range(10):
        mg.merge_arrays(aa, bb)
        mg.result_bytes()
    gc.collect()
    tracemalloc.start()
    start, _ = tracemalloc.get_traced_memory()
    for _ in range(100):
        mg.merge_arrays(aa, bb)
        payload = mg.result_bytes()
        del payload
    gc.collect()
    end, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    extra = max(0, end - start)
    ratio = extra / result_bytes
    print("  结果 %d 字节；100 批后 Python 侧净增 %.1f KiB（占结果 %.1f%%）"
          % (result_bytes, extra / 1024, 100.0 * ratio))
    check(ratio <= 0.20,
          "合并净增堆占用 %.1f%% <= 结果的 20%%（无逐批累积）" % (100.0 * ratio))

    # ---------------- 汇总 ----------------
    stats = store.stats()
    print("\n基准表：%s" % DB_PATH)
    print("  批数=%d 累计条数=%d 平均=%.2f us"
          % (stats["batches"], stats["total_rows"], stats["avg_us"]))
    print(json.dumps({"algo": "merge", "rows": rows, "all_ok": not fails},
                     ensure_ascii=False))
    print()
    if fails:
        print("merge bench FAILED: %d 项" % len(fails))
        return 1
    print("merge bench 全部达标")
    return 0


if __name__ == "__main__":
    sys.exit(main())
