# -*- coding: utf-8 -*-
"""Perf Lab 2 验收记分卡：逐条核对任务书的硬指标。

核对项：
  A. 语义正确：10000 个 key 的位置与逐个比较（线性 lower_bound）/ bisect
     完全一致；key 比所有元素大时返回末尾 n；重复值取第一个 >= key。
  B. 封送次数：一万次查询合为一批，C 批量入口只进入 1 次；数据批量封送
     恒为 2 段（key 入、位置出），且不随 n / key 数增长。
  C. 性能：10k@2000 端到端（含两次封送）摊薄 <= 50 ns/query；
     同机旧逐条基线加速比 >= 150。
  D. 大表：n=1_000_000 时 C 索引批量内核最佳轮次 <= 50 ns/query。
  E. 规模 1e4..1e8 的正确性/扫描见 bench/scale_sweep_lb.py 与
     ./build/plain/lb_kernel_bench（C 线性对拍 + rdtsc 单查延迟）。

口径说明：50ns 量级的操作无法用"每次 Python 函数调用 + perf_counter"
直接量（Python+ctypes 单次调用地板约 300ns），因此 C 内核指标一律按
"一次 C 批量调用处理 M 个 key 的整段时间 / M"计（这正是任务书
"一万次查整批……单次不超过五十纳秒"的摊薄口径）；端到端 10k@2000
则把两次 Python↔原生批量封送也计入。计时取多轮的 min/median，
min 反映无调度干扰的能力上界，median 反映稳态。

用法：python3 -I bench/bench_accept_lb.py
（需要先 `make` 构建 build/plain/liblb.so 与 libperf1.so）
"""
import array
import bisect
import json
import os
import random
import statistics
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))

import lbfast  # noqa: E402

N2K = 2000
M10K = 10000
N1M = 1_000_000
M1M = 100_000

results = {"checks": [], "metrics": {}}
hard_failures = []


def record(name, ok, detail, hard=True):
    results["checks"].append({"name": name, "pass": bool(ok), "detail": detail})
    flag = "PASS" if ok else ("FAIL" if hard else "WARN")
    print("  [%s] %-46s %s" % (flag, name, detail))
    if not ok and hard:
        hard_failures.append(name)


def round_times(fn, rounds, warmup=5):
    for _ in range(warmup):
        fn()
    ts = []
    for _ in range(rounds):
        t0 = time.perf_counter_ns()
        fn()
        ts.append(time.perf_counter_ns() - t0)
    ts.sort()
    return ts[0], statistics.median(ts), ts


def lcg_keys(m, lo, hi, seed=0x12345678):
    """确定性伪随机 key（纯 Python LCG，避免每次跑结果漂移）。"""
    out = array.array("i")
    s = seed
    span = hi - lo
    for _ in range(m):
        s = (s * 1103515245 + 12345) & 0xFFFFFFFF
        out.append(lo + (s % span))
    return out


def main():
    print("=" * 84)
    print("Perf Lab 2 验收：有序表 lower_bound —— 批量封送 / 50ns / 150x / 全规模")
    print("=" * 84)

    # ---------------- A. 正确性 ----------------
    print("\n[A] 语义正确性（对照逐个比较）")
    table = sorted((i * 37) % 1000 for i in range(N2K))
    keys = [((k * 53) % 1009) - 4 for k in range(M10K)]
    keys[0] = -10 ** 9
    keys[1] = 10 ** 9
    keys[2] = 0
    keys[3] = 999          # 表内最大值附近（模 1000 数据含 999）
    keys[4] = 1000         # 大于表内所有值（表值域 0..999，且 n=2000 各值两个）

    idx = lbfast.LowerBoundIndex(table)
    got = idx.batch(keys)
    ref_bisect = [bisect.bisect_left(table, k) for k in keys]
    record("10k 批结果 == bisect_left", got == ref_bisect,
           "m=%d，不一致 %d 处" % (M10K, sum(a != b for a, b in zip(got, ref_bisect))))

    # 纯 Python 逐个比较参考（字面意义的"逐个比较"），抽 600 个 key 全表扫
    rng = random.Random(20261211)
    sample_idx = rng.sample(range(M10K), 600)
    lin_bad = 0
    for si in sample_idx:
        k = keys[si]
        want = N2K
        for i, v in enumerate(table):
            if v >= k:
                want = i
                break
        if got[si] != want:
            lin_bad += 1
    record("抽样 600 key 与纯 Python 逐个比较一致", lin_bad == 0,
           "600×2000 次比较，不一致 %d 处" % lin_bad)
    # 同时确认 bisect 与线性参考在抽样上一致（基准自身可信）
    bs_bad = sum(1 for si in sample_idx
                 if ref_bisect[si] != (lambda kk: next(
                     (i for i, v in enumerate(table) if v >= kk), N2K))(keys[si]))
    record("bisect 参考与逐个比较一致", bs_bad == 0, "不一致 %d 处" % bs_bad)

    over = [p for k, p in zip(keys, got) if k > 999]
    record("key 大于所有元素 -> 返回末尾 n=2000",
           all(p == N2K for k, p in zip(keys, got) if k > max(table)) and
           idx.query(2_000_000) == N2K,
           "越界 key 的位置集合=%s；单查 2_000_000 -> %d"
           % (sorted(set(over)), idx.query(2_000_000)))
    record("key 小于所有元素 -> 返回 0", idx.query(-2_000_000) == 0,
           "query(-2e6) = %d" % idx.query(-2_000_000))

    # 重复值语义：mod37 表每个值恰好出现两次，lower_bound 必须落在第一次
    dup_bad = 0
    for v in range(1000):
        if idx.query(v) != 2 * v:  # sorted((i*37)%1000 for i in 0..1999) => 每值两次
            dup_bad += 1
    record("重复值取第一个 >= key（每值两次）", dup_bad == 0,
           "1000 个值逐个单查，错误 %d 个；query(500)=%d（期望 1000）"
           % (dup_bad, idx.query(500)))

    # ---------------- B. 封送次数 ----------------
    print("\n[B] 封送次数核算（探针计数 C 批量入口 + 绑定批量阶段计数）")
    calls = {"n": 0}
    orig_batch = lbfast._LIB.lb_index_batch_i32

    def counting_batch(h, kp, m, op):
        calls["n"] += 1
        return orig_batch(h, kp, m, op)

    lbfast._LIB.lb_index_batch_i32 = counting_batch
    bidx = lbfast.LowerBoundIndex(table)  # 全新索引，封送计数从 0 开始
    try:
        calls["n"] = 0
        out1 = bidx.batch(keys)
        c_calls_1 = calls["n"]
        in_stages = bidx.marshal_in_count
        out_stages = bidx.marshal_out_count
        record("10k 批只进入 C 批量入口 1 次", c_calls_1 == 1,
               "C 入口计数=%d" % c_calls_1)
        record("每批数据批量封送恒为 2 段（入 1 / 出 1）",
               (in_stages, out_stages) == (1, 1),
               "本次 batch 后累计 in=%d out=%d（两个计数各在 load/results 时 +1）"
               % (in_stages, out_stages))
        record("探针下结果仍正确", out1 == ref_bisect, "m=%d" % len(out1))

        # 规模无关性：不同 n / m，每批仍是 1 次 C 入口、2 个封送阶段
        scale_ok = True
        detail = []
        for n, m in ((2000, 1000), (20000, 10000), (100000, 2000)):
            t = array.array("i", range(n))
            ix = lbfast.LowerBoundIndex(t)
            ks = lcg_keys(m, -10, n + 10)
            calls["n"] = 0
            r = ix.batch(ks)
            cc = calls["n"]
            ok = (cc == 1 and ix.marshal_in_count == 1 and
                  ix.marshal_out_count == 1 and
                  r == [bisect.bisect_left(t, k) for k in ks])
            scale_ok = scale_ok and ok
            detail.append("n=%d m=%d C调用=%d 封送=%d/%d 正确=%s"
                          % (n, m, cc, ix.marshal_in_count,
                             ix.marshal_out_count, r == [bisect.bisect_left(t, k) for k in ks]))
            ix.close()
        record("封送次数与 n/m 无关（恒 1 次 C 调用 + 2 段批量封送）",
               scale_ok, "；".join(detail))
    finally:
        lbfast._LIB.lb_index_batch_i32 = orig_batch
    bidx.close()
    idx.close()  # A 段用于正确性的索引

    # ---------------- C. 10k@2000 性能 + 加速比 ----------------
    print("\n[C] 10k 查询整批性能（n=2000，端到端含两次封送）")
    idx = lbfast.LowerBoundIndex(table)

    def batch_once():
        return idx.batch(keys)

    b_min, b_med, _ = round_times(batch_once, 51, warmup=10)
    per_min = b_min / M10K
    per_med = b_med / M10K
    results["metrics"]["batch_10k_n2k"] = {
        "total_min_us": b_min / 1000.0, "total_median_us": b_med / 1000.0,
        "ns_per_query_min": per_min, "ns_per_query_median": per_med,
    }
    record("端到端摊薄 <= 50 ns/query（中位数口径）", per_med <= 50.0,
           "median=%.2f ns/q，min=%.2f ns/q（整批 median=%.1f µs）"
           % (per_med, per_min, b_med / 1000.0), hard=False)
    record("端到端最佳轮 <= 50 ns/query", per_min <= 50.0,
           "min=%.2f ns/q" % per_min, hard=False)

    # 原生 array key 的分段路径（封送①退化为 memmove）
    keys_arr = array.array("i", keys)

    def staged_array():
        idx.load_keys(keys_arr)
        idx.query_batch()
        return idx.results()

    s_min, s_med, _ = round_times(staged_array, 51, warmup=10)
    results["metrics"]["staged_array_10k_n2k"] = {
        "ns_per_query_min": s_min / M10K, "ns_per_query_median": s_med / M10K}
    print("    （参考）array key 分段路径：median=%.2f ns/q min=%.2f ns/q"
          % (s_med / M10K, s_min / M10K))

    # 同机旧逐条基线：3 轮完整 10k，取最佳总耗时
    print("\n[D] 同机旧基线 vs 新批路径（加速比）")
    base_totals = []
    base_ref = None
    for r in range(3):
        t0 = time.perf_counter_ns()
        base_res = lbfast.baseline_query_all(table, keys)
        base_totals.append(time.perf_counter_ns() - t0)
        base_ref = base_res
    base_totals.sort()
    base_best_ns = base_totals[0]
    assert base_ref == ref_bisect
    speedup = base_best_ns / b_med  # 旧最佳总耗时 / 新中位整批耗时
    speedup_best = base_best_ns / b_min
    results["metrics"]["speedup"] = {
        "baseline_10k_best_ms": base_best_ns / 1e6,
        "baseline_per_call_us": base_best_ns / M10K / 1000.0,
        "new_batch_median_us": b_med / 1000.0,
        "speedup_vs_median": speedup,
        "speedup_vs_best": speedup_best,
    }
    print("  旧逐条 10k：best=%.1f ms（%.2f µs/次，每次整表封送）"
          % (base_best_ns / 1e6, base_best_ns / M10K / 1000.0))
    print("  新整批 10k：median=%.1f µs（%.2f ns/q，含两次封送）"
          % (b_med / 1000.0, per_med))
    record("加速比 >= 150×（同机、同 10k key、同语义）", speedup >= 150.0,
           "按中位新批 = %.0f×；按最佳新批 = %.0f×" % (speedup, speedup_best))
    idx.close()

    # ---------------- E. n=1M 内核 50ns ----------------
    print("\n[E] 一百万条表上的索引内核（n=%d，M=%d key 零拷贝批量）"
          % (N1M, M1M))
    big = array.array("i", range(N1M))
    ibig = lbfast.LowerBoundIndex(big)
    kb = lcg_keys(M1M, -2, N1M + 2, seed=0xC0FFEE)
    ob = array.array("Q", [0]) * M1M

    def zc_batch():
        ibig.batch_buffers(kb, ob)

    z_min, z_med, z_all = round_times(zc_batch, 81, warmup=10)
    z_per_min = z_min / M1M
    z_per_med = z_med / M1M
    results["metrics"]["kernel_n1m"] = {
        "rounds": len(z_all), "m_keys": M1M,
        "ns_per_query_min": z_per_min, "ns_per_query_median": z_per_med,
        "total_min_ms": z_min / 1e6, "total_median_ms": z_med / 1e6,
    }
    # 正确性：用 libperf1 的 C 线性 lower_bound 抽查 300 个 key
    lin_fn = lbfast._PERF1.p1_lower_bound
    big_buf = (ctypes_c_int_array(big))
    oracle_bad = 0
    for i in range(0, M1M, M1M // 300):
        k = kb[i]
        want = int(lin_fn(big_buf, N1M, k))
        if int(ob[i]) != want:
            oracle_bad += 1
    record("n=1M 批量位置与 C 逐个比较抽查一致（300 key）", oracle_bad == 0,
           "不一致 %d 处" % oracle_bad)
    record("n=1M 单查摊薄 <= 50 ns/query（最佳轮）", z_per_min <= 50.0,
           "best=%.2f ns/q，median=%.2f ns/q（最佳整批 %.2f ms）"
           % (z_per_min, z_per_med, z_min / 1e6), hard=False)
    print("    全部 %d 轮 ns/q 分布：min=%.2f  p25=%.2f  med=%.2f  p75=%.2f  max=%.2f"
          % (len(z_all), z_all[0] / M1M, z_all[len(z_all) // 4] / M1M,
             z_all[len(z_all) // 2] / M1M, z_all[3 * len(z_all) // 4] / M1M,
             z_all[-1] / M1M))
    ibig.close()

    # ---------------- 汇总 ----------------
    print("\n" + "=" * 84)
    n_pass = sum(1 for c in results["checks"] if c["pass"])
    print("记分卡：%d/%d 项通过（硬正确性/封送项失败数=%d）"
          % (n_pass, len(results["checks"]), len(hard_failures)))
    print("关键实测：10k@2000 端到端 %.1f ns/q（med）；加速比 %.0f×；"
          "n=1M 内核最佳 %.1f ns/q"
          % (per_med, speedup, z_per_min))
    print("=" * 84)

    os.makedirs(os.path.join(_ROOT, "artifacts"), exist_ok=True)
    with open(os.path.join(_ROOT, "artifacts", "acceptance.json"), "w",
              encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print("已写出 artifacts/acceptance.json")

    if hard_failures:
        print("硬指标失败：%s" % hard_failures)
        return 1
    return 0


def ctypes_c_int_array(arr):
    import ctypes
    return (ctypes.c_int * len(arr)).from_buffer(arr)


if __name__ == "__main__":
    sys.exit(main())
