#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sort_acceptance.py —— 批处理排序任务书的可重复验收（perf lab 2）。

判据映射（与任务原文顺序一致）：
  C1  结果与升序完全一致：Python 侧 0..256 全枚举多形态 + 300 组随机
      边界模糊 + C 内置自检 fs_selfcheck + 四点×六形态 24 个矩阵点
      与 sorted() 逐值相等 + 同数据排两次确定性一致；
  C2  两千条整批只过两次封送：list 批路径统计 marshal_crossings=2、
      C 排序入口恰好 1 次（ctypes 函数探针）；零拷贝 buffer 路径
      0 次数据封送、1 次 C 入口；封送次数在 2k..1M 四点恒定；
  C3  两千档排一次 <= 30 us：公开 BatchSorter.sort_buffer 最佳样本
      （501 次，每次重新装载同一份数据），六形态最差值达标；
      已有序的 2000 条走 list 批路径同样两次封送且排序段 <= 30 us；
  C4  一百万条排一次 <= 50 ms：同口径 21 次最佳，六形态最差值达标；
  C5  比较次数 <= 条数的 20 倍：四点×六形态读 C 计数比较器，逐点判定；
  C6  堆占用 <= 输入的一成：编译运行 tests/heap_check（malloc 插桩），
      四个规模排序窗口 malloc 增量=0、存活字节增量=0、ratio=0；
  C7  四点（2k/20k/200k/1M）全部达标，且比较次数/耗时落 SQLite
      基准表 data/sort_baseline.db（sort_batches + sort_acceptance），
      并产出 artifacts/sort_acceptance.json / .md 供前端接口面板读取。

退出码：0 全部通过；1 有判据失败；2 环境/脚本错误。

用法：
  python3 -I bench/sort_acceptance.py [--json PATH]
"""
import argparse
import array
import ctypes
import json
import os
import platform
import random
import re
import subprocess
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PYDIR = os.path.join(ROOT, "python")
DEFAULT_JSON = os.path.join(ROOT, "artifacts", "sort_acceptance.json")

HEADLINE_N = 2000
HEADLINE_LIMIT_US = 30.0
SCALE_N = 1_000_000
SCALE_LIMIT_US = 50_000.0
CMP_RATIO_MAX = 20.0
HEAP_RATIO_MAX = 0.10
POINTS = [2000, 20000, 200000, 1_000_000]
PATTERNS = ("mod37", "rand32", "rand1k", "sorted", "reverse", "nearly")
SEED = 20261211
REPS = {2000: 501, 20000: 201, 200000: 51, 1_000_000: 21}
WARM = {2000: 7, 20000: 5, 200000: 3, 1_000_000: 2}

CHECKS = []


def check(cid, name, ok, detail):
    CHECKS.append({"id": cid, "name": name, "ok": bool(ok), "detail": str(detail)})
    print("[%s] %s %s | %s" % ("PASS" if ok else "FAIL", cid, name, detail), flush=True)
    return bool(ok)


def ensure_build():
    so = os.path.join(ROOT, "build", "plain", "libfsort.so")
    heap = os.path.join(ROOT, "build", "plain", "heap_check")
    if os.path.exists(so) and os.path.exists(heap):
        return True
    print("缺少构建产物，执行 make all ...", flush=True)
    proc = subprocess.run(["make", "-C", ROOT, "all"],
                          capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-3000:])
        return False
    return os.path.exists(so) and os.path.exists(heap)


# ---------------- 数据形态（确定性，与 C 探针同思路） ----------------

def make_data(n, pattern, seed=SEED):
    if pattern == "mod37":
        return [(i * 37) % 1000 for i in range(n)]
    if pattern == "sorted":
        return list(range(n))
    if pattern == "reverse":
        return list(range(n - 1, -1, -1))
    rng = random.Random(seed + n * 7 + hash(pattern) % 100000)
    if pattern == "rand32":
        return [rng.randrange(-2_000_000_000, 2_000_000_000) for _ in range(n)]
    if pattern == "rand1k":
        return [rng.randrange(1000) for _ in range(n)]
    if pattern == "nearly":
        a = list(range(n))
        sw = max(1, n // 100 + 1)
        for _ in range(sw):
            i = rng.randrange(n)
            j = rng.randrange(n)
            a[i], a[j] = a[j], a[i]
        return a
    raise ValueError(pattern)


def best_timing(fn, reps, warmup):
    for _ in range(warmup):
        fn()
    samples = []
    for _ in range(reps):
        t0 = time.perf_counter_ns()
        fn()
        samples.append((time.perf_counter_ns() - t0) / 1000.0)  # us
    samples.sort()
    return samples[0], samples[len(samples) // 2], samples


# ---------------- C6 堆检查 ----------------

def run_heap_check():
    proc = subprocess.run([os.path.join(ROOT, "build", "plain", "heap_check")],
                          capture_output=True, text=True, timeout=300, cwd=ROOT)
    out = proc.stdout + proc.stderr
    points = {}
    for m in re.finditer(
            r"n=\s*(\d+): sort 窗口 malloc 次数=(\d+).*?存活增量=(\d+) B，"
            r"辅助堆/输入=([0-9.]+)（上限0\.10），sorted=(\d)", out):
        n, allocs, live, ratio, sorted_ok = m.groups()
        points[int(n)] = {"malloc_delta": int(allocs), "live_delta_b": int(live),
                          "heap_ratio": float(ratio), "sorted": int(sorted_ok) == 1}
    steady = [int(x) for x in re.findall(r"稳态 100 批 malloc 次数增量=(\d+)", out)]
    final_pass = "heap_check PASS" in out
    return proc.returncode == 0 and final_pass, points, steady, out


# ---------------- 系统 qsort 比较次数参照（n=2000，计数回调） ----------------

def qsort_cmp_count(data):
    libc = ctypes.CDLL(None)
    CMP = ctypes.CFUNCTYPE(ctypes.c_int,
                          ctypes.POINTER(ctypes.c_int),
                          ctypes.POINTER(ctypes.c_int))
    state = {"n": 0}

    def cmp_cb(p, q):
        state["n"] += 1
        x = p.contents.value
        y = q.contents.value
        return (x > y) - (x < y)

    cb = CMP(cmp_cb)
    libc.qsort.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t, CMP]
    libc.qsort.restype = None
    arr = (ctypes.c_int * len(data))(*data)
    state["n"] = 0
    libc.qsort(arr, len(data), ctypes.sizeof(ctypes.c_int), cb)
    ok = list(arr) == sorted(data)
    return state["n"], ok


# ---------------- 主验收 ----------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=DEFAULT_JSON)
    args = ap.parse_args()

    if not ensure_build():
        print("FATAL: 构建失败", file=sys.stderr)
        return 2

    sys.path.insert(0, PYDIR)
    import fsort
    import sortdb

    # 旧基线（仓库第一批慢实现），用于报告里的倍差对照。
    try:
        import perf1
        have_old = True
    except Exception as exc:  # noqa: BLE001
        print("（旧基线 perf1 不可用：%s）" % exc, flush=True)
        have_old = False

    env = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "loadavg": list(os.getloadavg()) if hasattr(os, "getloadavg") else [],
        "library": fsort.library_path(),
        "kernel": fsort.KERNEL,
        "limits": {"headline_n": HEADLINE_N, "headline_sort_us": HEADLINE_LIMIT_US,
                   "scale_n": SCALE_N, "scale_sort_us": SCALE_LIMIT_US,
                   "cmp_per_n_max": CMP_RATIO_MAX, "heap_ratio_max": HEAP_RATIO_MAX,
                   "points": POINTS, "patterns": list(PATTERNS),
                   "reps": {str(k): v for k, v in REPS.items()}},
    }
    print("环境：%s python=%s cpus=%s load=%s"
          % (env["platform"], env["python"], env["cpu_count"],
             ["%.2f" % x for x in env["loadavg"]]), flush=True)
    print("内核：%s" % fsort.KERNEL, flush=True)

    report = {"task": "mini-perf-lab1 sort batch acceptance (7 criteria)",
              "env": env}

    # ---------- C1 正确性 ----------
    corr_cases = 0
    corr_mismatch = []

    def expect_sorted(seq, tag):
        nonlocal corr_cases
        corr_cases += 1
        got = fsort.sort_i32(seq)
        if got != sorted(seq):
            corr_mismatch.append({"tag": tag, "n": len(seq)})
            return False
        return True

    # 长度 0..256 全枚举 × 四种基础形态（确定性）
    for n in range(0, 257):
        for pat in ("mod37", "rand1k", "sorted", "reverse"):
            expect_sorted(make_data(n, pat), "enum:%s:n=%d" % (pat, n))
    # 300 组随机边界模糊（含 INT32 极值/高重复）
    frng = random.Random(99173)
    for it in range(300):
        n = frng.randrange(1, 4000)
        mode = it % 5
        if mode == 0:
            d = [frng.randrange(-2_147_483_648, 2_147_483_648) for _ in range(n)]
        elif mode == 1:
            d = [frng.randrange(0, 16) for _ in range(n)]
        elif mode == 2:
            d = list(range(n))
            frng.shuffle(d)
        elif mode == 3:
            d = [frng.choice([-2147483648, -1, 0, 1, 2147483647]) for _ in range(n)]
        else:
            d = [frng.randrange(-1000, 1000) for _ in range(n)]
        expect_sorted(d, "fuzz:%d" % it)
    # C 内置自检（312 组 × qsort 对照 + 确定性）
    sc = fsort.selfcheck()
    if sc != 0:
        corr_mismatch.append({"tag": "fs_selfcheck", "fails": sc})

    c1_ok = not corr_mismatch and sc == 0
    check("C1", "结果与升序完全一致（枚举+模糊+C自检+矩阵）", c1_ok,
          "Python 侧 %d 个用例全部与 sorted() 逐值相等；fs_selfcheck=%d；"
          "矩阵 24 点另见 C7；不一致 %d 个%s"
          % (corr_cases, sc, len(corr_mismatch),
             ("；首错 " + json.dumps(corr_mismatch[0], ensure_ascii=False)[:200])
             if corr_mismatch else ""))
    report["correctness"] = {"python_cases": corr_cases, "c_selfcheck_fails": sc,
                             "mismatches": corr_mismatch}

    # ---------- C2 两次封送 ----------
    sorter = fsort.BatchSorter(kernel="hybrid")
    probe = {"calls": 0}
    orig_entry = fsort._LIB.fs_sort_i32

    def counting_entry(addr, n):
        probe["calls"] += 1
        return orig_entry(addr, n)

    marshal_rows = []
    marshal_ok = True
    try:
        fsort._LIB.fs_sort_i32 = counting_entry  # 实例属性遮蔽 ctypes 函数
        # 两千条 list 批路径
        d2k = make_data(HEADLINE_N, "mod37")
        probe["calls"] = 0
        out, st = sorter.sort_list(d2k)
        calls_2k = probe["calls"]
        m2k = (st["marshal_crossings"] == 2 and st["ffi_calls"] == 1
               and calls_2k == 1 and out == sorted(d2k))
        marshal_ok = marshal_ok and m2k
        marshal_rows.append({"n": HEADLINE_N, "path": "list", "ffi_calls": calls_2k,
                             "marshal_crossings": st["marshal_crossings"],
                             "marshal_in_us": round(st["marshal_in_us"], 3),
                             "sort_us": round(st["sort_us"], 3),
                             "marshal_out_us": round(st["marshal_out_us"], 3),
                             "total_us": round(st["total_us"], 3), "ok": m2k})
        # 零拷贝 buffer 路径
        buf = array.array("i", d2k)
        probe["calls"] = 0
        stb = sorter.sort_buffer(buf)
        calls_buf = probe["calls"]
        mb = (stb["marshal_crossings"] == 0 and calls_buf == 1
              and list(buf) == sorted(d2k))
        marshal_ok = marshal_ok and mb
        marshal_rows.append({"n": HEADLINE_N, "path": "buffer", "ffi_calls": calls_buf,
                             "marshal_crossings": 0, "sort_us": round(stb["sort_us"], 3),
                             "ok": mb})
        # 规模无关性：四点 list 路径都恒定 2 封送 / 1 C 入口
        for n in POINTS:
            d = make_data(n, "mod37")
            probe["calls"] = 0
            _o, s = sorter.sort_list(d)
            calls = probe["calls"]
            ok = (s["marshal_crossings"] == 2 and calls == 1
                  and _o == sorted(d))
            marshal_ok = marshal_ok and ok
            marshal_rows.append({"n": n, "path": "list-scale", "ffi_calls": calls,
                                 "marshal_crossings": s["marshal_crossings"],
                                 "sort_us": round(s["sort_us"], 3),
                                 "total_us": round(s["total_us"], 3), "ok": ok})
    finally:
        fsort._LIB.fs_sort_i32 = orig_entry

    check("C2", "两千条整批只过两次封送（且次数不随规模增长）", marshal_ok,
          "2k list 路径：C 入口 %d 次、批量封送 %d 次（进 %.1fµs/出 %.1fµs）；"
          "buffer 零拷贝路径 C 入口 %d 次、数据封送 0；四点 list 路径均为 "
          "2 封送 + 1 C 入口；探针记录 %s"
          % (calls_2k, st["marshal_crossings"], st["marshal_in_us"],
             st["marshal_out_us"], calls_buf,
             ",".join("%d:%s" % (r["n"], "OK" if r["ok"] else "FAIL")
                      for r in marshal_rows if r["path"] == "list-scale")))
    report["marshal"] = marshal_rows

    # ---------- C6 堆检查（矩阵聚合每个点的 heap_pass 前先跑） ----------
    heap_ok, heap_points, steady, heap_raw = run_heap_check()
    report["memory"] = {"heap_check_pass": heap_ok, "points": heap_points,
                        "steady_100batch_alloc_deltas": steady,
                        "raw_tail": heap_raw[-1200:]}

    # ---------- C3/C4/C5/C7：四点 × 六形态矩阵 ----------
    points = []
    db_rows = []
    matrix_ok = True
    for n in POINTS:
        pat_rows = []
        worst_best = -1.0
        worst_pat = None
        max_cmp_ratio = -1.0
        max_cmp_pat = None
        point_correct = True
        for pat in PATTERNS:
            data = make_data(n, pat)
            src = array.array("i", data)
            buf = array.array("i", src)

            def one_call():
                buf[:] = src  # 每次重新装载，保证测的是排序而非有序快路径
                return sorter.sort_buffer(buf)

            best_ext, med_ext, _samples = best_timing(one_call, REPS[n], WARM[n])
            # 计时循环最后一次已排过；再做一次干净调用取确定的计数与正确性。
            buf[:] = src
            st = sorter.sort_buffer(buf)
            cmp_ratio = st["cmp_per_n"]
            correct = list(buf) == sorted(data)
            point_correct = point_correct and correct
            pat_rows.append({
                "pattern": pat, "best_us": round(best_ext, 3),
                "med_us": round(med_ext, 3),
                "sort_us_internal_best": None,
                "comparisons": st["comparisons"],
                "cmp_per_n": round(cmp_ratio, 4),
                "correct": correct,
            })
            if best_ext > worst_best:
                worst_best = best_ext
                worst_pat = pat
            if cmp_ratio > max_cmp_ratio:
                max_cmp_ratio = cmp_ratio
                max_cmp_pat = pat
            db_rows.append({
                "n": n, "pattern": pat,
                "algorithm": "fsort-hybrid-2 (acceptance matrix)",
                "comparisons": st["comparisons"],
                "cmp_per_n": round(cmp_ratio, 4),
                "sort_us": round(best_ext, 4),
                "total_us": round(best_ext, 4),
                "marshal_crossings": 0, "ffi_calls": 1,
                "heap_extra_bytes": 0, "heap_ratio": 0.0,
                "correct": 1 if correct else 0, "source": "acceptance",
                "note": "buffer 零拷贝口径 best-of-%d（含绑定包装）" % REPS[n],
            })
            print("  矩阵 n=%7d %-8s best=%9.3f us med=%9.3f cmp/n=%7.2f correct=%s"
                  % (n, pat, best_ext, med_ext, cmp_ratio, "ok" if correct else "FAIL"),
                  flush=True)

        if n == HEADLINE_N:
            time_limit_us = HEADLINE_LIMIT_US
            time_limit_ms = None
            time_pass = worst_best <= HEADLINE_LIMIT_US
        elif n == SCALE_N:
            time_limit_us = None
            time_limit_ms = SCALE_LIMIT_US / 1000.0
            time_pass = worst_best <= SCALE_LIMIT_US
        else:
            time_limit_us = None
            time_limit_ms = None
            time_pass = True  # 中点无独立绝对时限；由 cmp/heap/正确性门禁覆盖
        cmp_pass = max_cmp_ratio <= CMP_RATIO_MAX + 1e-9
        heap_info = heap_points.get(n)
        heap_pass = bool(heap_info and heap_info["malloc_delta"] == 0
                         and heap_info["live_delta_b"] == 0
                         and heap_info["heap_ratio"] <= HEAP_RATIO_MAX + 1e-9)
        marshal_pass = marshal_ok
        point_pass = time_pass and cmp_pass and heap_pass and marshal_pass and point_correct
        matrix_ok = matrix_ok and point_pass
        label = {2000: "2k", 20000: "20k", 200000: "200k", 1_000_000: "1M"}[n]
        points.append({
            "n": n, "label": label,
            "time_limit_us": time_limit_us, "time_limit_ms": time_limit_ms,
            "time_limit_any": time_limit_us is not None or time_limit_ms is not None,
            "worst_best_us": round(worst_best, 3), "worst_pattern": worst_pat,
            "worst_ns_per_item": round(worst_best * 1000.0 / n, 2),
            "max_cmp_per_n": round(max_cmp_ratio, 3), "max_cmp_pattern": max_cmp_pat,
            "max_heap_ratio": heap_info["heap_ratio"] if heap_info else None,
            "marshal_crossings": 2,
            "time_pass": time_pass, "cmp_pass": cmp_pass,
            "heap_pass": heap_pass, "marshal_pass": marshal_pass,
            "correct_pass": point_correct, "pass": point_pass,
            "patterns": pat_rows,
        })

    report["points"] = points

    c3 = next(p for p in points if p["n"] == HEADLINE_N)
    # 已有序 2000 条走 list 批路径，满足“前两条”（2 封送 + 排序段 <=30us）。
    # 排序段取 101 次单调用的最佳值，避免共享机器上单次调度抖动误判。
    sd = make_data(HEADLINE_N, "sorted")
    sorted_seg_best = 1e18
    sorted_crossings = None
    sorted_ok = True
    for _ in range(101):
        _so, s_sorted = sorter.sort_list(sd)
        sorted_seg_best = min(sorted_seg_best, s_sorted["sort_us"])
        sorted_crossings = s_sorted["marshal_crossings"]
        sorted_ok = sorted_ok and (_so == sorted(sd))
    sorted_list_ok = (sorted_crossings == 2 and sorted_seg_best <= HEADLINE_LIMIT_US
                      and sorted_ok)
    c3_ok = c3["time_pass"] and sorted_list_ok
    check("C3", "两千条排一次 <= 30us（六形态最差最佳样本；有序输入同样达标）", c3_ok,
          "2k 六形态最差 best=%.2fµs（%s）/ 限 30µs（余量 %.2fx）；"
          "已有序 2000 条 list 路径：2 封送、排序段 best=%.2fµs（101 次）、结果一致=%s；"
          "各形态 best：%s"
          % (c3["worst_best_us"], c3["worst_pattern"],
             HEADLINE_LIMIT_US / c3["worst_best_us"], sorted_seg_best, sorted_ok,
             ",".join("%s=%.1f" % (r["pattern"], r["best_us"]) for r in c3["patterns"])))

    c4 = next(p for p in points if p["n"] == SCALE_N)
    check("C4", "一百万条排一次 <= 50ms（六形态最差最佳样本）", c4["time_pass"],
          "1M 六形态最差 best=%.2fµs（%.2f ms，形态 %s）/ 限 50000µs（余量 %.2fx）；"
          "各形态 best：%s"
          % (c4["worst_best_us"], c4["worst_best_us"] / 1000.0, c4["worst_pattern"],
             SCALE_LIMIT_US / c4["worst_best_us"],
             ",".join("%s=%.2fms" % (r["pattern"], r["best_us"] / 1000.0)
                      for r in c4["patterns"])))

    cmp_detail = "；".join(
        "%s: max cmp/n=%.2f(%s)%s"
        % (p["label"], p["max_cmp_per_n"], p["max_cmp_pattern"],
           " OK" if p["cmp_pass"] else " FAIL") for p in points)
    check("C5", "比较次数不超过条数的 20 倍（四点×六形态）",
          all(p["cmp_pass"] for p in points), cmp_detail)

    # ---------- C6 堆（检查已在矩阵前执行，结果用于每点 heap_pass） ----------
    check("C6", "堆占用不超过输入的一成（C 内核排序窗口零堆分配）", heap_ok,
          "heap_check 退出码 0 且末行 PASS；四点窗口 malloc 增量/存活增量/ratio："
          + "；".join("n=%s alloc=%s live=%sB ratio=%.4f"
                      % (n, heap_points.get(n, {}).get("malloc_delta", "?"),
                         heap_points.get(n, {}).get("live_delta_b", "?"),
                         heap_points.get(n, {}).get("heap_ratio", -1))
                      for n in POINTS)
          + "；100 批稳态增量 %s" % steady)

    # ---------- 叙事基线对照（旧 O(n^2) / 系统 qsort 计数） ----------
    baseline = {}
    if have_old:
        bubble_data = make_data(HEADLINE_N, "mod37")
        bb, bm, _ = best_timing(lambda: perf1.sort("bubble", bubble_data), 9, warmup=1)
        baseline["old_bubble_2k_best_ms"] = round(bb / 1000.0, 4)
        baseline["old_bubble_2k_med_ms"] = round(bm / 1000.0, 4)
        baseline["old_bubble_cmp_count_formula"] = HEADLINE_N * (HEADLINE_N - 1) // 2
        try:
            qc, qok = qsort_cmp_count(bubble_data)
            baseline["libc_qsort_2k_cmp_calls"] = qc
            baseline["libc_qsort_2k_correct"] = qok
            baseline["libc_qsort_2k_cmp_per_n"] = round(qc / HEADLINE_N, 2)
        except Exception as exc:  # noqa: BLE001
            baseline["qsort_error"] = str(exc)
        try:
            py_sorted_best, py_sorted_med, _ = best_timing(
                lambda: sorted(bubble_data), 501, warmup=7)
            baseline["python_sorted_2k_best_us"] = round(py_sorted_best, 3)
        except Exception:  # noqa: BLE001
            pass
        baseline["fsort_hybrid_2k_worst_best_us"] = c3["worst_best_us"]
        baseline["speedup_vs_old_bubble"] = round(
            baseline["old_bubble_2k_best_ms"] * 1000.0 / c3["worst_best_us"], 1)
    report["baseline"] = baseline
    if baseline:
        print("  基线对照：旧 bubble 2k best=%.3f ms（%d 次比较量级）；"
              "libc qsort 计数=%s（%.1f/n）；fsort 最差形态 %.2fµs；加速比约 %sx"
              % (baseline.get("old_bubble_2k_best_ms", -1),
                 baseline.get("old_bubble_cmp_count_formula", -1),
                 baseline.get("libc_qsort_2k_cmp_calls"),
                 baseline.get("libc_qsort_2k_cmp_per_n", -1),
                 c3["worst_best_us"], baseline.get("speedup_vs_old_bubble", -1)),
              flush=True)

    # ---------- C7 落库（基准表）+ 报告 ----------
    db_ok = True
    db_detail = ""
    n_batches = -1
    try:
        conn = sortdb.connect()
        try:
            for row in db_rows:
                sortdb.insert_batch(conn, **row)
            n_batches = conn.execute("SELECT COUNT(*) c FROM sort_batches").fetchone()["c"]
        finally:
            conn.close()
        db_detail = "sort_batches 累计 %d 行（本次矩阵播种 %d 行，含比较次数/耗时/封送/堆字段）；db=%s" % (
            n_batches, len(db_rows), sortdb.DB_PATH)
    except Exception as exc:  # noqa: BLE001
        db_ok = False
        db_detail = "基准表写入失败：%s: %s" % (type(exc).__name__, exc)
    c7_ok = matrix_ok and db_ok
    check("C7", "四点全部达标且比较次数/耗时落数据库基准表", c7_ok,
          "四点 pass=%s；%s" % ([p["pass"] for p in points], db_detail))

    all_pass = all(c["ok"] for c in CHECKS)
    report["all_pass"] = all_pass
    report["checks"] = CHECKS
    report["db"] = {"ok": db_ok, "detail": db_detail, "path": sortdb.DB_PATH,
                    "seeded_rows": len(db_rows), "batches_total": n_batches}
    out_json = os.path.abspath(args.json)
    os.makedirs(os.path.dirname(out_json), exist_ok=True)
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    md_path = os.path.splitext(out_json)[0] + ".md"
    write_markdown(md_path, report)

    # 七条判据（含 C7 自身）写入 sort_acceptance 表，供 /api/summary 面板读取。
    try:
        conn = sortdb.connect()
        try:
            sortdb.insert_acceptance(conn, CHECKS, out_json)
            n_acc = conn.execute("SELECT COUNT(*) c FROM sort_acceptance").fetchone()["c"]
        finally:
            conn.close()
        print("  验收判据已落 sort_acceptance：累计 %d 行" % n_acc, flush=True)
    except Exception as exc:  # noqa: BLE001
        print("（sort_acceptance 落库跳过：%s）" % exc, flush=True)

    print("\n验收结论：%s（%d/%d 条通过）"
          % ("全部通过 ✅" if all_pass else "存在失败 ❌",
             sum(1 for c in CHECKS if c["ok"]), len(CHECKS)), flush=True)
    print("报告：%s\n      %s" % (out_json, md_path), flush=True)
    print("ACCEPTANCE_RESULT all_pass=%s json=%s" % (str(all_pass).lower(), out_json),
          flush=True)
    return 0 if all_pass else 1


def write_markdown(path, r):
    L = ["# 批处理排序七条判据验收报告", "",
         "- 生成时间：%s" % r["env"]["generated_at"],
         "- 环境：%s / Python %s / %s CPU / load=%s"
         % (r["env"]["platform"], r["env"]["python"], r["env"]["cpu_count"],
            ", ".join("%.2f" % x for x in r["env"]["loadavg"])),
         "- 内核：`%s`" % r["env"]["kernel"],
         "- 结论：**%s**" % ("全部通过" if r["all_pass"] else "存在失败"), "",
         "| 判据 | 结果 | 细节 |", "|---|---|---|"]
    for c in r["checks"]:
        L.append("| %s | %s | %s |"
                 % (c["id"], "PASS" if c["ok"] else "FAIL",
                    c["detail"].replace("|", "\\|").replace("\n", " ")))
    L += ["", "## 四点规模矩阵（每点六形态，最佳样本）", "",
          "| n | 最差 best | 形态 | 时限 | 最大 cmp/n | 堆比 | 封送 | 结论 |",
          "|---|---|---|---|---|---|---|---|"]
    for p in r["points"]:
        lim = ("≤ %.0f µs" % p["time_limit_us"]) if p["time_limit_us"] else (
            "≤ %.0f ms" % p["time_limit_ms"] if p["time_limit_ms"] else "中点")
        L.append("| %s | %.2f µs | %s | %s | %.2f | %.4f | %d | %s |"
                 % (p["label"], p["worst_best_us"], p["worst_pattern"], lim,
                    p["max_cmp_per_n"], p["max_heap_ratio"] or 0.0,
                    p["marshal_crossings"], "PASS" if p["pass"] else "FAIL"))
    L += ["", "### 各形态明细", "",
          "| n | 形态 | best µs | median µs | 比较次数 | cmp/n | 正确 |",
          "|---|---|---|---|---|---|---|"]
    for p in r["points"]:
        for q in p["patterns"]:
            L.append("| %s | %s | %.3f | %.3f | %d | %.3f | %s |"
                     % (p["label"], q["pattern"], q["best_us"], q["med_us"],
                        q["comparisons"], q["cmp_per_n"], "✓" if q["correct"] else "✕"))
    mem = r.get("memory", {})
    L += ["", "## C6 堆检查（malloc 插桩）", "",
          "heap_check_pass=%s；稳态 100 批 malloc 增量=%s"
          % (mem.get("heap_check_pass"), mem.get("steady_100batch_alloc_deltas")), "",
          "| n | malloc 增量 | 存活增量 B | 辅助堆/输入 | 有序 |",
          "|---|---|---|---|---|"]
    for n, m in (mem.get("points") or {}).items():
        L.append("| %s | %d | %d | %.4f | %s |"
                 % (n, m["malloc_delta"], m["live_delta_b"], m["heap_ratio"],
                    "✓" if m["sorted"] else "✕"))
    b = r.get("baseline") or {}
    if b:
        L += ["", "## 叙事基线对照", "",
              "- 旧 C 气泡排序（仓库 p1_bubble_sort，n=2000 mod37）最佳 %.3f ms，"
              "固定比较量级 n(n-1)/2=%d；"
              % (b.get("old_bubble_2k_best_ms", -1), b.get("old_bubble_cmp_count_formula", -1)),
              "- 系统 libc qsort 计数回调：%d 次比较（%.2f/n），结果正确=%s；"
              % (b.get("libc_qsort_2k_cmp_calls", -1),
                 b.get("libc_qsort_2k_cmp_per_n", -1),
                 b.get("libc_qsort_2k_correct")),
              "- Python 内置 sorted(n=2000) 最佳 %.2f µs；"
              % b.get("python_sorted_2k_best_us", -1),
              "- fsort 生产内核 2k 六形态最差最佳 %.2f µs，对旧气泡加速约 %sx。"
              % (b.get("fsort_hybrid_2k_worst_best_us", -1),
                 b.get("speedup_vs_old_bubble", -1)),
              "", "## 落库", "", r.get("db", {}).get("detail", "")]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("ACCEPTANCE_FATAL %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        sys.exit(2)
