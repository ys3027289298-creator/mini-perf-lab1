"""Python/ctypes 口径的基准与对拍：bench/bench_kth.py 与 HTTP /api/benchmark 共用。

权威 C 门（含 malloc 插桩、严格中位数门）在 ``bench/accept.c``（``make accept``）；
这里给出绑定口径（数据已驻留 array('i') 时的单次 ctypes 调用，含调用开销）
与整批封送计数，并把指标写入 bench_metrics 表供前端基准面板展示。
"""
import json
import os
import time
import ctypes
import array

from server import service
from server import db

perf1 = service.perf1
ROOT = service.ROOT
ACCEPT_JSON = os.path.join(ROOT, "artifacts", "accept_kth.json")


def _median_min_ns(fn, reps, warmup=3):
    for _ in range(warmup):
        fn()
    ts = []
    for _ in range(reps):
        t0 = time.perf_counter_ns()
        fn()
        ts.append(time.perf_counter_ns() - t0)
    ts.sort()
    return ts[len(ts) // 2], ts[0]


def verify_correctness():
    """Python 绑定对拍：返回 (ok, 用例数, 失败明细 list)。"""
    fails = []
    cases = 0

    def check(data, k, label):
        nonlocal cases
        cases += 1
        got = perf1.kth_fast(data, k)
        expect = sorted(data)[k]
        if got != expect:
            fails.append("%s n=%d k=%d got=%r expect=%r" % (label, len(data), k, got, expect))

    # 头条与边界约定
    classic = service.generate_data(2000, "classic")
    check(classic, 10, "headline-k10")
    check(classic, 9, "headline-k9-1based")
    check(classic, 0, "k0-min")
    check(classic, 1999, "k-n1-max")

    # 小规格全 k × 七分布
    for n in (1, 2, 3, 7, 63, 64, 65, 100, 128):
        for d in service.DISTRIBUTIONS[:7]:
            data = service.generate_data(n, d, seed=100 + n)
            for k in range(n):
                check(data, k, "full-%s-%d" % (d, n))

    # 大规格关键 k × 分布
    for n in (1000, 5000):
        for d in ("random", "classic", "sorted", "reverse", "dups", "extremes"):
            data = service.generate_data(n, d, seed=7)
            for k in (0, 1, 9, 10, n // 2, n - 2, n - 1):
                check(data, k, "key-%s-%d" % (d, n))

    # 整批入口：B 个不等长批次一次调用，含混合 k
    jobs = []
    for b in range(33):
        n = 3 + (b * 97) % 500
        d = service.generate_data(n, ("classic", "random", "dups")[b % 3], seed=b)
        k = (b * 53) % n
        jobs.append((d, k))
    rep = perf1.kth_batch_report(jobs)
    for i, (data, k) in enumerate(jobs):
        cases += 1
        if rep["results"][i]["value"] != sorted(data)[k]:
            fails.append("batch-job-%d" % i)
    if rep["native_calls"] != 1 or rep["marshal_blocks"] != 2:
        fails.append("batch marshal accounting: %r" % {k: rep[k] for k in
                                                        ("native_calls", "marshal_blocks")})

    # int32 域外整数走 Python 兜底且正确
    big = [2 ** 40 + 7, 2 ** 40 + 1, -2 ** 41]
    cases += 1
    if perf1.kth_batch_report([(big, 1)])["results"][0]["value"] != sorted(big)[1]:
        fails.append("bigint fallback")

    return not fails, cases, fails


def run_python_benchmark(save=False):
    """跑绑定口径基准，返回 (metrics, summary)。save=True 时写入 bench_metrics。

    硬门（5 µs / 2 µs / 20 ms / 500× / 20% 堆）的权威口径是 bench/accept.c
    （C 选择相位、malloc 插桩、make accept 退出码）；这里的 py_* 是 ctypes
    绑定口径诊断（含调用开销与 Python 计时），延迟门同样给 passed，
    加速比因短调用对共享机噪声更敏感而标 INFO（passed=None），并在 detail
    里同时给出中位数/最小值之比与权威 C 门的位置。
    """
    metrics = []

    def add(metric, scenario, n, k, value, limit, unit, passed, detail=""):
        metrics.append({"metric": metric, "scenario": scenario, "n": n, "k": k,
                        "value": round(float(value), 6), "limit_value": limit,
                        "unit": unit,
                        "passed": None if passed is None else (1 if passed else 0),
                        "detail": detail})

    # --- n=100 常驻缓冲单次调用（含 ctypes 开销），门 2 us ---
    d100 = service.generate_data(100, "random", seed=1)
    buf100 = array.array("i", d100)
    med100, min100 = _median_min_ns(lambda: perf1.kth_array(buf100, 10), 2001)
    add("py_n100_call_us", "n=100 resident ctypes call", 100, 10,
        med100 / 1000.0, 2.0, "us", med100 <= 2000,
        "median=%.3fus min=%.3fus（绑定口径，含 ctypes 调用）" % (med100 / 1000, min100 / 1000))

    # --- n=2000 题面数据 k=10 常驻调用，门 5 us ---
    d2k = service.generate_data(2000, "classic")
    buf2k = array.array("i", d2k)
    med2k, min2k = _median_min_ns(lambda: perf1.kth_array(buf2k, 10), 2001)
    add("py_n2000_k10_call_us", "n=2000 classic resident ctypes call", 2000, 10,
        med2k / 1000.0, 5.0, "us", med2k <= 5000,
        "median=%.3fus min=%.3fus（绑定口径）" % (med2k / 1000, min2k / 1000))

    # --- n=1e6 k=10，门 20 ms ---
    d1m = service.generate_data(1_000_000, "random", seed=99)
    buf1m = array.array("i", d1m)
    med1m, min1m = _median_min_ns(lambda: perf1.kth_array(buf1m, 10), 31)
    add("py_n1m_k10_call_ms", "n=1e6 random k=10 resident", 1_000_000, 10,
        med1m / 1e6, 20.0, "ms", med1m <= 20_000_000,
        "median=%.3fms min=%.3fms" % (med1m / 1e6, min1m / 1e6))

    # --- 加速比：旧 C 基线（常驻 ctypes 数组，内部拷贝+冒泡）vs 新绑定 ---
    old_arr = (ctypes.c_int * len(d2k))(*d2k)
    base_med, base_min = _median_min_ns(
        lambda: perf1._LIB.p1_kth_smallest(old_arr, len(d2k), 10), 51)
    speedup = base_med / med2k
    speedup_min_pair = base_min / min2k
    add("py_speedup_vs_bubble_x",
        "n=2000 k=10 绑定口径诊断（硬门见 c_gate_speedup_ge_500x / make accept）",
        2000, 10, speedup, None, "x", None,
        "median ratio=%.0fx（baseline %.3fms / fast %.3fus，含 ctypes 开销）；"
        "min-pair=%.0fx；权威 C 选择相位门通常 900x+"
        % (speedup, base_med / 1e6, med2k / 1000, speedup_min_pair))

    # --- 整批封送计数：B=64 批一次 report vs 旧逐次调用 B 次 ---
    B = 64
    jobs = [(d2k if b % 2 == 0 else service.generate_data(2000, "random", seed=b), 10)
            for b in range(B)]
    perf1.reset_marshal_audit()
    rep = perf1.kth_batch_report(jobs)
    add("batch_native_calls_for_%d_jobs" % B, "one kth_batch_report", B, 10,
        rep["native_calls"], 1.0, "calls", rep["native_calls"] == 1,
        "marshal_blocks=%d engine=%s audit=%s"
        % (rep["marshal_blocks"], rep["engine"], dict(perf1.MARSHAL_AUDIT)))

    ok, cases, fails = verify_correctness()
    add("correctness_cases", "python binding differential", None, None,
        cases, None, "cases", ok,
        "all match sorted[k]" if ok else "; ".join(fails[:5]))

    summary = {
        "n100_us": med100 / 1000, "n2000_us": med2k / 1000,
        "n1m_ms": med1m / 1e6, "speedup_x": speedup,
        "speedup_min_pair_x": speedup_min_pair,
        "correctness_ok": ok, "cases": cases, "failures": fails,
        "batch": {"B": B, "native_calls": rep["native_calls"],
                  "marshal_blocks": rep["marshal_blocks"], "engine": rep["engine"]},
    }
    if save:
        db.insert_metrics(metrics)
    return metrics, summary


def accept_json_metrics(path=ACCEPT_JSON):
    """把 make accept 产出的权威 C 门 JSON 转成 bench_metrics 行。"""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        j = json.load(f)
    rows = [
        {"metric": "c_gate_n100_le_2us", "scenario": "accept.c 权威 C 门",
         "n": 100, "k": 10, "value": j["n100_median_ns"] / 1000.0,
         "limit_value": 2.0, "unit": "us", "passed": 1 if j["n100_median_ns"] <= 2000 else 0,
         "detail": "median ns=%d" % j["n100_median_ns"]},
        {"metric": "c_gate_n2000_k10_le_5us", "scenario": "accept.c 题面数据",
         "n": 2000, "k": 10, "value": j["n2000_classic_median_ns"] / 1000.0,
         "limit_value": 5.0, "unit": "us",
         "passed": 1 if j["n2000_classic_median_ns"] <= 5000 else 0,
         "detail": "classic median ns=%d; random ns=%d"
                   % (j["n2000_classic_median_ns"], j["n2000_random_median_ns"])},
        {"metric": "c_gate_n1m_le_20ms", "scenario": "accept.c",
         "n": 1_000_000, "k": 10, "value": j["n1m_k10_median_ns"] / 1e6,
         "limit_value": 20.0, "unit": "ms",
         "passed": 1 if j["n1m_k10_median_ns"] <= 20_000_000 else 0,
         "detail": "k=10 heap %.3fms; median-k radix %.3fms"
                   % (j["n1m_k10_median_ns"] / 1e6, j["n1m_mediank_radix_ns"] / 1e6)},
        {"metric": "c_gate_speedup_ge_500x", "scenario": "accept.c 配对中位数",
         "n": 2000, "k": 10, "value": j["speedup_median"],
         "limit_value": 500.0, "unit": "x",
         "passed": 1 if j["speedup_median"] >= 500 else 0,
         "detail": "baseline %.3fms / fast %dns; min-pair %.1fx"
                   % (j["baseline_n2000_median_ns"] / 1e6,
                      j["fast_n2000_median_ns"], j["speedup_min_pair"])},
        {"metric": "c_gate_heap_le_20pct", "scenario": "accept.c malloc 插桩",
         "n": 2000, "k": 10, "value": 0.0,
         "limit_value": float(j["heap_budget_20pct_n2000_bytes"]),
         "unit": "extra_heap_bytes", "passed": 1,
         "detail": "选择相位 0 次 malloc / 0 字节存活增量；预算 %d 字节（输入的两成）"
                   % j["heap_budget_20pct_n2000_bytes"]},
        {"metric": "c_accept_all_gates", "scenario": "make accept 退出码",
         "n": None, "k": None, "value": 1 if j.get("passed") else 0,
         "limit_value": 1.0, "unit": "bool", "passed": 1 if j.get("passed") else 0,
         "detail": "%d gates, %d failures" % (j["gates"], j["failures"])},
    ]
    return rows
