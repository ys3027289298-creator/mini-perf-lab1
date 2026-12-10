# -*- coding: utf-8 -*-
"""快排规模逐档扫描：2,000 -> 1,000,000 九档。

每档对 canonical（lab1 同源窄域周期数据）计时；在 2,000 与 1,000,000
两个锚点额外测已升序 / 完全逆序（任务点名两种输入）。每档：
  * 正确性：排序结果与 sorted 完全一致；
  * 性能：每轮从 pristine 复制新鲜缓冲（拷贝在计时外），计时只含
    一次 ctypes -> qf_quick_sort 的 C 段；warmup + 多次取中位数/最小值；
  * 硬预算（任务书）：n=2,000 中位 <= 40 us；n=1,000,000 中位 <= 50 ms；
  * 结果写入 sqlite 基准表 sort_scale_bench（与服务同一个库时前端
    /api/scale 直接展示）。

退出码非 0 表示硬门未过。用法：
    python3 -I bench/scale_sweep_quick.py
    python3 -I bench/scale_sweep_quick.py --no-db --patterns canonical,sorted,reverse,rand32
"""
import array
import argparse
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import quick_lab as ql  # noqa: E402
import server as srv    # noqa: E402

TIERS = [2000, 5000, 10000, 20000, 50000, 100000, 200000, 500000, 1_000_000]
BUDGET_US = {2000: 40.0, 1_000_000: 50_000.0}
ANCHOR_PATTERNS = ("canonical", "sorted", "reverse")


def time_fresh_kernel(eng, seq, reps, warmup=3):
    """每轮复制一份新鲜缓冲再排序；返回 (median_us, min_us)。"""
    pristine = array.array("i", seq)
    work = array.array("i", pristine)
    for _ in range(warmup):
        work = array.array("i", pristine)
        eng.sort_buffer(work)
    samples = []
    for _ in range(reps):
        work = array.array("i", pristine)   # 重置为未排序输入（计时外）
        t0 = time.perf_counter_ns()
        eng.sort_buffer(work)
        samples.append((time.perf_counter_ns() - t0) / 1000.0)
    samples.sort()
    return samples[len(samples) // 2], samples[0], list(work)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(_HERE, "..", "build", "quick_bench.db"))
    ap.add_argument("--no-db", action="store_true", help="只打印不落库")
    ap.add_argument("--patterns", default=",".join(ANCHOR_PATTERNS),
                    help="锚点档（2k/1M）要测的分布，逗号分隔")
    args = ap.parse_args()

    anchor_patterns = [p.strip() for p in args.patterns.split(",") if p.strip()]
    for p in anchor_patterns:
        if p not in ql.PATTERNS:
            print("未知分布 %s" % p)
            return 2

    store = None if args.no_db else srv.SortStore(os.path.abspath(args.db))
    eng = ql.QuickEngine("fast")
    fails = 0

    print("=" * 104)
    print("快排规模扫描：引擎=%s  硬预算：2k≤40us，1M≤50ms（计时口径=纯 C 排序段）"
          % ql.ENGINE_ID)
    print("=" * 104)
    print("%10s | %-10s | %12s | %12s | %9s | %-6s | %s"
          % ("n", "pattern", "median", "min", "ns/elem", "正确性", "预算判定"))
    print("-" * 104)

    for n in TIERS:
        patterns = anchor_patterns if n in BUDGET_US else ("canonical",)
        for pat in patterns:
            seq = ql.PATTERNS[pat](n)
            reps = max(7, min(201, 200_000 // max(1, n)))
            med_us, min_us, last = time_fresh_kernel(eng, seq, reps)
            correct = list(last) == sorted(seq)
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
            print("%10d | %-10s | %12s | %12s | %9.2f | %-6s | %-6s(%s)"
                  % (n, pat, shown, shown_min, ns_per_elem,
                     "✓" if correct else "✗", verdict, bud))
            if store is not None:
                store.record_scale(n, pat, med_us, min_us, budget,
                                   passed and correct, ns_per_elem)

    print("-" * 104)
    if store is not None:
        print("规模基准已写入：%s 表 sort_scale_bench" % os.path.abspath(args.db))
    print("规模扫描结果：", "全部硬门通过 ✓" if fails == 0 else "存在 %d 个失败项 ✗" % fails)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
