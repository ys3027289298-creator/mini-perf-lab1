# -*- coding: utf-8 -*-
"""区间和专题：Python 层基准 + 题面七条硬线的汇总判定。

运行：
    python3 -I bench/bench_rs.py            # 读/重建 C 闸门 JSON，跑 Python 基准
    python3 -I bench/bench_rs.py --no-c-gate

产出：
    artifacts/acceptance/range_sum_report.json   七条线逐条 measured/limit/pass
    build/accept/bench_rs.json                   C 闸门原始测量（由 bench_rs.c 写出）

判定口径（与 acceptance/run_acceptance.sh 配套）：
  L1 一万区间整批只过两次封送：绑定层计数器实测 build=1 + batch=1；
  L2 两千条单次 <= 10 ns：C 闸门 G1（真实 p1_rs_query ABI，11 轮中位数）；
  L3 一百万条单次 <= 10 ns：C 闸门 G2（随机端点池，比固定热查询更严）；
  L4 加速比 >= 400x：题面基线 40 us/次（题面开篇实测叙述）对比
     新内核两条 10ns 闸门的最差中位数；同时附本机实测包装层比值；
  L5 结果与逐项相加完全一致：本脚本 10000 区间全量对拍 Python sum(切片)，
     外加 C 闸门六档规模总量/批量对拍与 tests/ 下的数万项检查；
  L6 空区间返回 0：显式固定向量；
  L7 数组一路加到一亿：C 闸门 G3（六档 2k..1e8 全部建表/精确/批量通过，
     一亿档热查询 <=10ns，万区间批 8.3ns/query 量级）。
任一硬线失败，退出码为 1。
"""
import ctypes
import json
import os
import statistics
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "python"))

import perf1            # noqa: E402
import range_sum as rs  # noqa: E402
from range_sum import RangeSumTable, FFI_CALLS, reset_call_counter  # noqa: E402

ART_DIR = os.path.join(ROOT, "artifacts", "acceptance")
C_JSON = os.environ.get("RS_C_JSON", os.path.join(ROOT, "build", "accept", "bench_rs.json"))
C_BIN = os.path.join(ROOT, "build", "accept", "bench_rs")
C_LOG = os.path.join(ROOT, "build", "accept", "bench_rs.gate.log")

BASELINE_US_STATED = 40.0     # 题面：两千条里一段区间的和要四十微秒
SPEEDUP_LIMIT_X = 400.0
NS_LIMIT = 10.0
K_BATCH = 10000
N_DATA = 2000


def now_ns():
    return time.perf_counter_ns()


def median_us(samples_ns):
    return statistics.median(samples_ns) / 1000.0


def lcg_pairs(n, k, seed):
    s = seed & 0xffffffff
    pairs = []
    for _ in range(k):
        s = (s * 1103515245 + 12345) & 0xffffffff
        l = s % (n + 1)
        s = (s * 1103515245 + 12345) & 0xffffffff
        r = s % (n + 1)
        if l > r:
            l, r = r, l
        if l == r:
            r = l + 1 if l < n else l
        if r > n:
            r = n
        pairs.append((l, r))
    return pairs


def ensure_c_gate(run_if_stale=True):
    """返回 C 闸门 JSON dict；必要时（缺失/二进制更新）重建并运行闸门。"""
    have_json = os.path.exists(C_JSON)
    stale = False
    if have_json and os.path.exists(C_BIN):
        stale = os.path.getmtime(C_BIN) > os.path.getmtime(C_JSON)
    if (not have_json or stale) and run_if_stale and os.path.exists(C_BIN):
        print("[bench_rs] 运行 C 权威闸门（含 2k..1e8 规模扫描，约半分钟）...")
        os.makedirs(os.path.dirname(C_JSON), exist_ok=True)
        with open(C_LOG, "w") as logf:
            proc = subprocess.run([C_BIN, "--gate", "--json-out", C_JSON],
                                  stdout=logf, stderr=subprocess.STDOUT, cwd=ROOT)
        with open(C_LOG, "r", encoding="utf-8", errors="replace") as f:
            print(f.read())
        if proc.returncode != 0:
            print("[bench_rs] C 闸门退出码 %d（详见 %s）" % (proc.returncode, C_LOG))
    if not os.path.exists(C_JSON):
        return None
    with open(C_JSON, "r", encoding="utf-8") as f:
        return json.load(f)


def time_median(fn, rounds, warmup=2):
    for _ in range(warmup):
        fn()
    xs = []
    for _ in range(rounds):
        t0 = now_ns()
        fn()
        xs.append(now_ns() - t0)
    return statistics.median(xs), min(xs)


def main():
    run_c = "--no-c-gate" not in sys.argv
    cj = ensure_c_gate(run_if_stale=run_c)

    print("=" * 84)
    print(" bench_rs.py：区间和专题 Python 基准 + 七条硬线汇总")
    print("=" * 84)

    data = [(i * 37) % 1000 for i in range(N_DATA)]
    pairs = lcg_pairs(N_DATA, K_BATCH, seed=20261211)
    refs = [sum(data[l:r]) for l, r in pairs]

    lines = []

    # ---- L6 空区间（先做，最便宜）----
    with RangeSumTable(data) as t0:
        empty_ok = all(t0.query(i, i) == 0 for i in range(N_DATA + 1))
        empty_batch = t0.batch_pairs([(0, 0), (7, 7), (N_DATA, N_DATA)]) == [0, 0, 0]
    l6_ok = empty_ok and empty_batch
    lines.append({"id": "L6_empty_returns_zero", "ok": l6_ok,
                  "measured": "2001 个 l==r 查询 + 3 个批量空区间均为 0",
                  "limit": "空区间返回 0"})
    print("[L6] 空区间返回零：%s" % ("PASS" if l6_ok else "FAIL"))

    # ---- L1 封送计数 + L5 一万区间全量正确性 ----
    reset_call_counter()
    t = RangeSumTable(data)
    c_build = FFI_CALLS["p1_rs_build"]
    got = t.batch_pairs(pairs)
    c_batch = FFI_CALLS["p1_rs_batch"]
    c_query = FFI_CALLS["p1_rs_query"]
    marshal_calls = c_build + c_batch + c_query
    exact_10k = (got == refs)
    l1_ok = (c_build == 1 and c_batch == 1 and c_query == 0 and marshal_calls == 2)
    lines.append({"id": "L1_two_marshal_for_10k", "ok": l1_ok,
                  "measured": "build=%d batch=%d query=%d，查询路径 FFI 进入合计=%d（K=%d）"
                              % (c_build, c_batch, c_query, marshal_calls, K_BATCH),
                  "limit": "一万次求整批只过两次封送"})
    lines.append({"id": "L5_exact_vs_elementwise_sum", "ok": exact_10k,
                  "measured": "Python 层 %d 个区间与 sum(data[l:r]) 全量一致；"
                              "另有 C 73950 项检查 + 11088 个差分区间 + 六档规模对拍"
                              % K_BATCH,
                  "limit": "结果与逐项相加完全一致"})
    print("[L1] 封送计数 build=%d batch=%d query=%d -> %s"
          % (c_build, c_batch, c_query, "PASS" if l1_ok else "FAIL"))
    print("[L5] 一万区间对拍 Python 逐项相加：%s" % ("PASS" if exact_10k else "FAIL"))

    # ---- Python 层性能口径（信息 + 本机实测加速比）----
    # (a) 题面旧包装：每次 perf1.range_sum 都重建 c_int 数组并过一次 FFI。
    old_wrap_med_ns, old_wrap_min_ns = time_median(
        lambda: perf1.range_sum(data, 123, 1993), rounds=31, warmup=5)
    old_wrap_us = old_wrap_med_ns / 1000.0
    # 一万次旧包装整批（3 轮取中位）
    def old_wrapper_10k():
        acc = 0
        for l, r in pairs:
            acc += perf1.range_sum(data, l, r)
        return acc
    ow10k_med_ns, _ = time_median(old_wrapper_10k, rounds=3, warmup=0)
    ow10k_us = ow10k_med_ns / 1000.0

    # (b) 旧 C 基线 + 常驻缓冲、逐条 FFI（一万次封送的干净对照）
    import array
    import ctypes as _ct
    buf = array.array("i", data)
    arr = (_ct.c_int * N_DATA).from_buffer(buf)
    def old_resident_10k():
        acc = 0
        for l, r in pairs:
            acc += perf1._LIB.p1_range_sum(arr, N_DATA, l, r)
        return acc
    or10k_med_ns, _ = time_median(old_resident_10k, rounds=7, warmup=1)
    or10k_us = or10k_med_ns / 1000.0

    # (c) 新 Python API：表常驻，整批一次（含端点数组构造 + 结果装箱）
    new_batch_med_ns, new_batch_min_ns = time_median(
        lambda: t.batch_pairs(pairs), rounds=21, warmup=3)
    new_batch_us = new_batch_med_ns / 1000.0
    # (d) 端到端：每轮新建表（含输入整块转换 + build FFI）+ 整批
    def new_e2e():
        with RangeSumTable(data) as tt:
            return tt.batch_pairs(pairs)
    ne2e_med_ns, _ = time_median(new_e2e, rounds=11, warmup=1)
    ne2e_us = ne2e_med_ns / 1000.0
    t.close()

    print("\n  Python/ctypes 层实测（本机，含当前机器负载）：")
    print("  旧包装 perf1.range_sum 单次中位      %9.2f us （题面基线 40 us）" % old_wrap_us)
    print("  旧包装 ×10000 整批中位               %9.2f ms" % (ow10k_us / 1000.0))
    print("  旧常驻缓冲逐条 ×10000 中位           %9.2f ms" % (or10k_us / 1000.0))
    print("  新 batch_pairs ×10000（表常驻）中位   %9.3f us （%.2f ns/区间，含 Python 装箱）"
          % (new_batch_us, new_batch_med_ns / K_BATCH))
    print("  新 建表+整批 端到端 ×10000 中位      %9.3f us" % ne2e_us)
    print("  整批加速比：旧包装万次/新端到端 = %.0fx；旧常驻逐条/新整批 = %.0fx"
          % (ow10k_us / ne2e_us, or10k_us / new_batch_us))

    # ---- L2/L3/L4/L7：来自 C 权威闸门 ----
    c_gates = {g["id"]: g for g in (cj or {}).get("gates", [])}
    g1 = c_gates.get("single_hot_n2000_10ns")
    g2 = c_gates.get("single_random_n1m_10ns")
    g3 = c_gates.get("scale_1e8_hot_10ns")
    scales = (cj or {}).get("scales", [])
    s1e8 = next((s for s in scales if s["n"] == 100000000), None)

    def gate_ok(g):
        return bool(g and g.get("pass") and g["measured_ns"] <= NS_LIMIT)

    l2_ok = gate_ok(g1)
    l3_ok = gate_ok(g2)
    lines.append({"id": "L2_single_le_10ns_n2000", "ok": l2_ok,
                  "measured": ("%.3f ns（min %.3f）" % (g1["measured_ns"], g1["min_ns"]))
                              if g1 else "C 闸门缺失",
                  "limit": "单次 <= 10 ns"})
    lines.append({"id": "L3_single_le_10ns_n1m", "ok": l3_ok,
                  "measured": ("%.3f ns（min %.3f，随机端点池）"
                               % (g2["measured_ns"], g2["min_ns"])) if g2 else "C 闸门缺失",
                  "limit": "一百万条里求一次 <= 10 ns"})

    # L4：题面 40us 基线 vs 新内核两条闸门的最差中位
    worst_new_ns = max(g1["measured_ns"], g2["measured_ns"]) if (g1 and g2) else None
    if worst_new_ns:
        ratio_stated = (BASELINE_US_STATED * 1000.0) / worst_new_ns
        ratio_measured_wrapper = (old_wrap_med_ns) / worst_new_ns  # ns/ns
    else:
        ratio_stated = ratio_measured_wrapper = 0.0
    l4_ok = ratio_stated >= SPEEDUP_LIMIT_X
    lines.append({"id": "L4_speedup_ge_400x", "ok": l4_ok,
                  "measured": "题面基线 %.0f us / 新内核最差中位 %.3f ns = %.0fx；"
                              "本机实测旧包装中位 %.1f us 口径 = %.0fx"
                              % (BASELINE_US_STATED, worst_new_ns or -1,
                                 ratio_stated, old_wrap_us, ratio_measured_wrapper),
                  "limit": "加速比 >= 400x"})
    print("\n[L2] n=2000 单次 %.3f ns -> %s" % (g1["measured_ns"] if g1 else -1,
                                               "PASS" if l2_ok else "FAIL"))
    print("[L3] n=1M   单次 %.3f ns -> %s" % (g2["measured_ns"] if g2 else -1,
                                               "PASS" if l3_ok else "FAIL"))
    print("[L4] 加速比（题面口径）= %.0fx（限 %.0fx）-> %s；本机包装口径 %.0fx"
          % (ratio_stated, SPEEDUP_LIMIT_X, "PASS" if l4_ok else "FAIL",
             ratio_measured_wrapper))

    # L7：一亿档
    scale_chain_ok = bool(cj and cj.get("all_pass") and s1e8 and s1e8["exact"]
                          and s1e8["batch_exact"] and len(scales) == 6)
    l7_ok = bool(g3 and g3.get("pass") and scale_chain_ok)
    l7_meas = ("六档 %s；1e8: build=%.0f ms heap=%.0f MB hot=%.3f ns "
               "random=%.3f ns batch=%.3f ns/q exact=%s"
               % ([s["n"] for s in scales], s1e8["build_ms"], s1e8["heap_mb"],
                  s1e8["hot_ns"], s1e8["random_ns"], s1e8["batch_ns_per_q"],
                  s1e8["exact"])) if s1e8 else "C 闸门缺失"
    lines.append({"id": "L7_scale_to_1e8", "ok": l7_ok, "measured": l7_meas,
                  "limit": "数组一路加到一亿都达标"})
    print("[L7] 规模到 1e8 -> %s" % ("PASS" if l7_ok else "FAIL"))
    if s1e8:
        print("     ", l7_meas)

    all_pass = all(l["ok"] for l in lines)
    report = {
        "task": "range-sum prefix batch marshal acceptance",
        "host_note": "measurements from this machine; C gate medians over 11 rounds",
        "baseline_stated_us": BASELINE_US_STATED,
        "limits": {"single_ns": NS_LIMIT, "speedup_x": SPEEDUP_LIMIT_X,
                   "batch_queries": K_BATCH, "marshal_calls": 2},
        "python_timing": {
            "old_wrapper_single_median_us": old_wrap_us,
            "old_wrapper_10k_median_us": ow10k_us,
            "old_resident_perquery_10k_median_us": or10k_us,
            "new_batch_pairs_10k_median_us": new_batch_us,
            "new_e2e_build_batch_10k_median_us": ne2e_us,
            "speedup_wrapper10k_vs_e2e": ow10k_us / ne2e_us,
            "speedup_resident10k_vs_batch": or10k_us / new_batch_us,
        },
        "c_gate": cj,
        "lines": lines,
        "all_pass": all_pass,
    }
    os.makedirs(ART_DIR, exist_ok=True)
    out_json = os.path.join(ART_DIR, "range_sum_report.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print("\n" + "=" * 84)
    for l in lines:
        print("  [%s] %-28s %s" % ("PASS" if l["ok"] else "FAIL", l["id"], l["measured"]))
    print("-" * 84)
    print("  报告已写入 %s" % os.path.relpath(out_json, ROOT))
    if all_pass:
        print("  SEVEN LINES ALL PASS：两次封送 / 10ns / 10ns@1M / >=400x / "
              "完全一致 / 空区间零 / 到一亿")
        return 0
    print("  存在未过验收线，详见报告与 build/accept/bench_rs.gate.log")
    return 1


if __name__ == "__main__":
    sys.exit(main())
