# -*- coding: utf-8 -*-
"""旋转规模逐档扫描：2,000 -> 1,000,000 九档，可选 --with-100m 加一亿档。

每档：
  * 正确性：单次旋转结果与直接公式 expected[i]=src[(i+k)%n] 完全一致；
  * 性能：warmup + 多次计时取中位数/最小值（perf_counter_ns）；
  * 硬预算（任务书）：n=2,000/k=5 中位数 <= 5 us；n=1,000,000 <= 10 ms；
    --with-100m 时 n=100,000,000 <= 1 s；
  * 结果写入 sqlite 基准表 rotate_scale_bench（与服务端同一个库时，
    前端 /api/scale 直接展示）。

退出码非 0 表示有硬门未过。用法：
    python3 -I bench/scale_sweep_rotate.py
    python3 -I bench/scale_sweep_rotate.py --with-100m --db build/rotate_bench.db
"""
import array
import argparse
import os
import statistics
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import rotate_lab as rl  # noqa: E402
import server as srv      # noqa: E402

TIERS = [2000, 5000, 10000, 20000, 50000, 100000, 200000, 500000, 1_000_000]
BUDGET_US = {2000: 5.0, 1_000_000: 10_000.0, 100_000_000: 1_000_000.0}


def time_buffer(eng, buf, k, reps, warmup=5):
    for _ in range(warmup):
        eng.rotate_buffer(buf, k)
    samples = []
    for _ in range(reps):
        t0 = time.perf_counter_ns()
        eng.rotate_buffer(buf, k)
        samples.append(time.perf_counter_ns() - t0)
    samples.sort()
    return samples[len(samples) // 2] / 1000.0, samples[0] / 1000.0


def lab_data(n):
    return [(i * 37) % 1000 for i in range(n)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--algo", default="fast", choices=rl.ALGOS)
    ap.add_argument("--db", default=os.path.join(_HERE, "..", "build", "rotate_bench.db"))
    ap.add_argument("--with-100m", action="store_true", help="追加一亿条档位（约 400MB）")
    ap.add_argument("--no-db", action="store_true", help="只打印不落库")
    args = ap.parse_args()

    sizes = list(TIERS)
    if args.with_100m:
        sizes.append(100_000_000)

    store = None if args.no_db else srv.RotateStore(os.path.abspath(args.db))
    eng = rl.RotateEngine(algo=args.algo)
    k = args.k
    fails = 0

    print("=" * 96)
    print("旋转规模扫描：引擎=%s k=%d  （硬预算：2k≤5us，1M≤10ms%s）"
          % (rl.ENGINE_ID, k, "，1e8≤1s" if args.with_100m else ""))
    print("=" * 96)
    print("%10s | %12s | %10s | %9s | %-8s | %s"
          % ("n", "median", "min", "ns/elem", "正确性", "预算判定"))
    print("-" * 96)

    for n in sizes:
        if n >= 100_000_000:
            src = array.array("i", range(n))          # 400MB，避免 Python 大 list
            chk = array.array("i", src)
            eng.rotate_buffer(chk, k)
            # 大档只核对边界窗口与总和（旋转保持求和不变）
            kk = k % n
            correct = (chk[0] == kk and chk[1] == kk + 1 and
                       chk[n - 1] == kk - 1 and sum(chk) == n * (n - 1) // 2)
            tbuf = array.array("i", range(n))
            reps = 3
        else:
            data = lab_data(n)
            want = rl.expected_left(data, k)
            chk = array.array("i", data)
            eng.rotate_buffer(chk, k)
            correct = list(chk) == want
            tbuf = array.array("i", data)
            reps = max(7, min(200, 200_000 // n))

        med_us, min_us = time_buffer(eng, tbuf, k, reps)
        ns_per_elem = med_us * 1000.0 / n
        budget = BUDGET_US.get(n)
        if budget is None:
            verdict = "—"
            passed = True
        else:
            passed = med_us <= budget
            verdict = "✓ 达标" if passed else "✗ 超预算"
            if not passed:
                fails += 1
        if not correct:
            fails += 1
        shown = ("%.3f ms" % (med_us / 1000.0)) if med_us >= 1000 else ("%.2f us" % med_us)
        shown_min = ("%.3f ms" % (min_us / 1000.0)) if min_us >= 1000 else ("%.2f us" % min_us)
        bud = ("%.0f us" % budget) if budget is not None and budget < 1000 else \
              ("%.0f ms" % (budget / 1000.0) if budget is not None else "—")
        print("%10d | %12s | %10s | %9.2f | %-8s | %-6s(%s)"
              % (n, shown, shown_min, ns_per_elem, "✓" if correct else "✗", verdict, bud))

        if store is not None:
            store.record_scale(n, k, med_us, min_us, budget, passed and correct,
                                ns_per_elem)

    print("-" * 96)
    if store is not None:
        print("规模基准已写入：%s 表 rotate_scale_bench" % os.path.abspath(args.db))
    print("规模扫描结果：", "全部硬门通过 ✓" if fails == 0 else "存在 %d 个失败项 ✗" % fails)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
