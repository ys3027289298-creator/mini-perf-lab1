# -*- coding: utf-8 -*-
"""区间计数验收：16M 个 int32，逐项断言任务里的五条要求。

运行：python3 -I bench/bench_count_range.py

五条同时满足才打印 PASS：
  1. 结果等于逐个比较数出来的个数
  2. 全部落在区间内时结果等于总数
  3. 全部落在区间外时结果为零
  4. 区间只有一端时结果也对
  5. 数一遍不超过 4 ms（16M 个元素，多轮取最小耗时）
"""
import array
import os
import random
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))

import perf1  # noqa: E402

N = 16_000_000
BUDGET_MS = 4.0
INT_MIN = -2 ** 31
INT_MAX = 2 ** 31 - 1


def timed(buffer, lo, hi, rounds=10, batches=4):
    """多轮计时取最小：本机是共享 WSL2，偶发抢占会让单次读数偏高，
    min 反映内核自身能力，也让验收在噪声下稳定可复现。
    同一档分多批复测、取较优，避免整段测量窗口都被别的进程占走。"""
    best = float("inf")
    c = 0
    for _ in range(batches):
        b, cc = timed_once(buffer, lo, hi, rounds)
        if b < best:
            best, c = b, cc
    return best, c


def timed_once(buffer, lo, hi, rounds):
    best = float("inf")
    c = 0
    for _ in range(rounds):
        t0 = time.perf_counter()
        c = perf1.count_in_range_buffer(buffer, lo, hi)
        dt = (time.perf_counter() - t0) * 1e3
        if dt < best:
            best = dt
    return best, c


def ref_count(buffer, lo, hi):
    return sum(1 for v in buffer if lo <= v <= hi)


def main():
    rng = random.Random(20261212)
    kernel = perf1.count_kernel()
    print("kernel =", kernel, " n =", N)

    def make(fn):
        buf = array.array("i", [0]) * 0
        buf.extend(fn())
        return buf

    # 五种分布：混合、全落区间内、全落区间外、单端区间
    # mixed 取 0..1000 的均匀分布，[100,200] 命中约 1.6M，校验的是非零计数
    mixed = make(lambda: [rng.randint(0, 1000) for _ in range(N)])
    all_in = make(lambda: [rng.randint(100, 200) for _ in range(N)])
    all_out_above = make(lambda: [rng.randint(201, 10 ** 6) for _ in range(N)])
    all_out_below = make(lambda: [rng.randint(INT_MIN, 99) for _ in range(N)])

    results = []

    print("\n[1] 结果等于逐个比较")
    t_ms, got = timed(mixed, 100, 200)
    ref = ref_count(mixed, 100, 200)
    ok1 = got == ref and got > 0
    print("  mixed [100,200]: count=%d ref=%d  %s  (%.2f ms)"
          % (got, ref, "ok" if ok1 else "FAIL", t_ms))
    results.append(("结果等于逐个比较", ok1, "count=%d" % got, "%.2f ms" % t_ms))

    print("\n[2] 全部落在区间内 → 结果等于总数")
    t_in, got_in = timed(all_in, 100, 200)
    ok2 = got_in == N
    print("  all-in: count=%d n=%d  %s  (%.2f ms)"
          % (got_in, N, "ok" if ok2 else "FAIL", t_in))
    results.append(("全落区间内 = 总数", ok2, "count=%d" % got_in, "%.2f ms" % t_in))

    print("\n[3] 全部落在区间外 → 结果为零")
    t_out1, got_out1 = timed(all_out_above, 100, 200)
    t_out2, got_out2 = timed(all_out_below, 100, 200)
    ok3 = got_out1 == 0 and got_out2 == 0
    t_out = max(t_out1, t_out2)
    print("  all-out(上方): count=%d  %.2f ms；all-out(下方): count=%d  %.2f ms  %s"
          % (got_out1, t_out1, got_out2, t_out2, "ok" if ok3 else "FAIL"))
    results.append(("全落区间外 = 0", ok3, "count=0", "%.2f ms" % t_out))

    print("\n[4] 区间只有一端")
    t_lo, got_lo = timed(mixed, INT_MIN, 200)
    t_hi, got_hi = timed(mixed, 100, INT_MAX)
    ref_lo = ref_count(mixed, INT_MIN, 200)
    ref_hi = ref_count(mixed, 100, INT_MAX)
    ok4 = got_lo == ref_lo and got_hi == ref_hi
    print("  [INT_MIN,200]: count=%d ref=%d；[100,INT_MAX]: count=%d ref=%d  %s"
          % (got_lo, ref_lo, got_hi, ref_hi, "ok" if ok4 else "FAIL"))
    results.append(("单端区间正确", ok4, "ok", "%.2f ms" % max(t_lo, t_hi)))

    print("\n[5] 数一遍 ≤ %.1f ms" % BUDGET_MS)
    worst = max(t_ms, t_in, t_out, t_lo, t_hi)
    ok5 = worst <= BUDGET_MS
    print("  最慢一档 %.2f ms（预算 %.1f ms，数据已预热）  %s"
          % (worst, BUDGET_MS, "ok" if ok5 else "FAIL"))
    results.append(("单遍 ≤ %.1f ms" % BUDGET_MS, ok5, "%.2f ms" % worst, ""))

    print("\n" + "=" * 64)
    all_ok = all(r[1] for r in results)
    for name, ok, detail, t in results:
        print(" %-24s %-22s %-10s %s" % (name, detail, t, "PASS" if ok else "FAIL"))
    print("=" * 64)
    print("总体：", "PASS" if all_ok else "FAIL")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
