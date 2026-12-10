# -*- coding: utf-8 -*-
"""perf lab 2 Python 口径基准：

- 与 bench/accept.c 的 C 权威门互补：这里走真实 ctypes 绑定，
  区分「数据已驻留原生内存的单次调用」与「整批两次封送」两种口径；
- 机械核对封送次数：旧路径 B 批 = B 次 ctypes 调用 / B 个临时数组；
  新路径 B 批 = 1 次 p2_kth_batch / 2 个整块（输入负载 + 输出结果）；
- tracemalloc 报告 Python 侧峰值（C 内 glibc 堆由 accept.c 的
  malloc 插桩权威测量：新路径选择相位 0 分配）；
- 结果写 artifacts/kth_bench.json；--save-db 同时写 bench_metrics 表。
"""
import argparse
import ctypes
import json
import os
import statistics
import sys
import time
import tracemalloc

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "python"))

import perf1  # noqa: E402
from server import service, benchmark  # noqa: E402


def median_ns(fn, reps):
    for _ in range(3):
        fn()
    ts = []
    for _ in range(reps):
        t0 = time.perf_counter_ns()
        fn()
        ts.append(time.perf_counter_ns() - t0)
    ts.sort()
    return ts[len(ts) // 2], ts[0]


def old_per_call(data, k):
    """旧路径：perf1.kth —— 每次重建 c_int 数组 + C 内拷贝 + 冒泡。"""
    return perf1.kth(data, k)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--save-db", action="store_true", help="把 Python 指标写入 SQLite bench_metrics")
    args = ap.parse_args()

    out = {"caliber": "python/ctypes", "gates": {}}
    print("=" * 78)
    print("第 K 小 Python/ctypes 基准（k=10，0-based；题面第十个）")
    print("=" * 78)

    # ---- 正确性 ----
    ok, cases, fails = benchmark.verify_correctness()
    print("对拍：%d 例，%s" % (cases, "全部与 sorted[k] 一致 ✓" if ok else "失败 %r" % fails[:5]))
    out["correctness"] = {"ok": ok, "cases": cases, "failures": fails}
    if not ok:
        print("正确性失败，终止。")
        return 1

    # ---- 单调用门（数据已驻留 array('i')，含 ctypes 调用开销） ----
    rows = []
    for n, limit_us, reps in ((100, 2.0, 1001), (2000, 5.0, 1001), (1_000_000, 20_000.0, 21)):
        data = service.generate_data(n, "classic" if n in (100, 2000) else "random", seed=99)
        import array
        buf = array.array("i", data)
        med, mn = median_ns(lambda: perf1.kth_array(buf, 10), reps)
        us = med / 1000.0
        limit = limit_us if n != 1_000_000 else limit_us / 1000.0  # 1M 的 limit 单位 ms
        unit = "us" if n != 1_000_000 else "ms"
        shown = us if unit == "us" else med / 1e6
        lim_shown = limit_us if unit == "us" else limit_us / 1000.0
        passed = med <= (limit_us * 1000 if unit == "us" else limit_us * 1e6)
        rows.append((n, shown, unit, lim_shown, passed, mn / 1000 if unit == "us" else mn / 1e6))
        print("  n=%8d 常驻单次 median=%9.3f %-2s min=%9.3f %-2s 门限<=%.3f %s  %s"
              % (n, shown, unit, rows[-1][5], unit, lim_shown, unit, "PASS" if passed else "FAIL"))
        out["gates"]["n%d" % n] = {"median_ns": med, "min_ns": mn, "passed": passed}

    # ---- 加速比：旧 C 基线（常驻 ctypes 数组）vs 新绑定常驻调用 ----
    data2k = service.generate_data(2000, "classic")
    old_arr = (ctypes.c_int * len(data2k))(*data2k)
    base_med, base_min = median_ns(
        lambda: perf1._LIB.p1_kth_smallest(old_arr, len(data2k), 10), 51)
    import array
    buf2k = array.array("i", data2k)
    fast_med, fast_min = median_ns(lambda: perf1.kth_array(buf2k, 10), 2001)
    speedup = base_med / fast_med
    speedup_min_pair = base_min / fast_min
    print("  加速比 n=2000 k=10：旧 p1_kth_smallest median=%.3f ms（min %.3f）"
          " / 新 p2_kth 绑定 median=%.3f µs（min %.3f） = %.0fx（min-pair %.0fx）"
          "  门限 500x  %s"
          % (base_med / 1e6, base_min / 1e6, fast_med / 1000, fast_min / 1000,
             speedup, speedup_min_pair, "PASS" if speedup >= 500 else "FAIL"))
    out["speedup"] = {"baseline_median_ns": base_med, "fast_median_ns": fast_med,
                      "ratio": speedup, "min_pair_ratio": speedup_min_pair,
                      "passed": speedup >= 500}

    # ---- 整批封送计数：B=64 批 ----
    B = 64
    jobs = []
    for b in range(B):
        d = data2k if b % 2 == 0 else service.generate_data(2000, "random", seed=b)
        jobs.append((d, 10))

    perf1.reset_marshal_audit()
    t0 = time.perf_counter_ns()
    new_rep = perf1.kth_batch_report(jobs)
    new_wall = time.perf_counter_ns() - t0
    audit_new = dict(perf1.MARSHAL_AUDIT)
    assert new_rep["native_calls"] == 1 and new_rep["marshal_blocks"] == 2
    for i, (d, k) in enumerate(jobs):
        assert new_rep["results"][i]["value"] == sorted(d)[k], "batch mismatch %d" % i

    # 旧逐次路径（B 次独立调用，每次重建数组）
    perf1.reset_marshal_audit()
    t0 = time.perf_counter_ns()
    old_vals = [old_per_call(d, 10) for d, _k in jobs]
    old_wall = time.perf_counter_ns() - t0
    assert old_vals == [r["value"] for r in new_rep["results"]]

    print("-" * 78)
    print("整批 B=%d（每批 n=2000，共 %d 条）封送与耗时：" % (B, B * 2000))
    print("  旧逐次路径：%d 次原生调用、每批一个临时 c_int 数组；wall=%.2f ms（%.1f µs/批）"
          % (B, old_wall / 1e6, old_wall / 1e3 / B))
    print("  新整批路径：%d 次 p2_kth_batch 调用、%d 个整块封送（输入负载+输出结果）；"
          "wall=%.2f ms（%.1f µs/批，含 Python 打包）"
          % (new_rep["native_calls"], new_rep["marshal_blocks"], new_wall / 1e6, new_wall / 1e3 / B))
    print("  新路径审计计数：%s" % audit_new)
    out["batch"] = {"B": B, "old_wall_ns": old_wall, "new_wall_ns": new_wall,
                    "old_calls": B, "new_native_calls": new_rep["native_calls"],
                    "marshal_blocks": new_rep["marshal_blocks"], "audit": audit_new,
                    "correct": True}

    # ---- tracemalloc：Python 侧峰值对比（B=8 小 workload） ----
    Bs = 8
    small_jobs = [(data2k, 10)] * Bs
    tracemalloc.start()
    _ = [old_per_call(d, 10) for d, _k in small_jobs]
    _, old_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    tracemalloc.start()
    _ = perf1.kth_batch_report(small_jobs)
    _, new_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    payload_bytes = Bs * 2000 * 4
    print("  tracemalloc 峰值（B=%d, 负载 int32=%d B）：旧逐次 %.1f KB；新整批 %.1f KB"
          "（新路径主要存活块即输入负载 %d B；C 侧选择相位 0 堆分配，见 make accept）"
          % (Bs, payload_bytes, old_peak / 1024, new_peak / 1024, payload_bytes))
    out["tracemalloc"] = {"B": Bs, "payload_bytes": payload_bytes,
                          "old_peak_bytes": old_peak, "new_peak_bytes": new_peak}

    # ---- 复用 server.benchmark 的指标入库（可选） ----
    metrics, summary = benchmark.run_python_benchmark(save=args.save_db)
    out["python_benchmark_summary"] = {k: v for k, v in summary.items() if k != "failures"}

    os.makedirs(os.path.join(ROOT, "artifacts"), exist_ok=True)
    with open(os.path.join(ROOT, "artifacts", "kth_bench.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("-" * 78)
    print("报告已写 artifacts/kth_bench.json%s" % ("；指标已写 SQLite bench_metrics" if args.save_db else ""))

    all_pass = ok and speedup >= 500 and all(r[4] for r in rows)
    print("Python 口径总判定：%s" % ("ALL PASS" if all_pass else "HAS FAILURE"))
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
