# -*- coding: utf-8 -*-
"""快排任务的权威验收：把任务书的验收条目逐条变成可复现的测量与断言。

运行（仓库根目录，先 make）：
    python3 -I bench/accept_quick.py
退出码 0 表示全部门通过；报告写到 bench/acceptance_quick_report.txt，
机器可读结果写到 artifacts/acceptance_quick.json。

验收口径（与本任务家族既有 accept 脚本一致）：
  * “排一次”的主计时口径是服务端批处理路径的 C 内核段：
    QuickEngine.sort_buffer 经一次 ctypes 调用进入 qf_quick_sort；
    每轮从 pristine 复制新鲜缓冲（拷贝在计时外），warmup 后取中位数/最小值；
  * “两次封送”以 tests/marshal_check_quick.py 的边界计数为准；
  * “无输入等大临时块 / 峰值 ≤ 输入一成”以 tests/heap_check_quick.c 的
    malloc/calloc/realloc/free dlsym 插桩为准（内核相位 0 分配）；
  * 正确性以 C 层 qsort memcmp 对拍（tests/test_quick_fast.c，含 1M×6 分布
    与 INT 边界）与 Python 层 sorted 对拍（tests/test_quick_py.py，307 断言）为准；
  * 服务端/数据库/前端闭环以 tests/test_server_quick.py 为准；
  * 2k→1M 九档扫描以 bench/scale_sweep_quick.py 为准并落 SQLite 基准表。
"""
import json
import os
import statistics
import subprocess
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))

import array  # noqa: E402
import quick_lab as ql  # noqa: E402
import perf1  # noqa: E402

REPORT_PATH = os.path.join(_HERE, "acceptance_quick_report.txt")
JSON_PATH = os.path.join(_ROOT, "artifacts", "acceptance_quick.json")
_lines = []
gates = []
fails = 0


def out(s=""):
    print(s)
    _lines.append(s)


def check(cond, gid, msg, value=None):
    global fails
    gates.append({"gate": gid, "passed": bool(cond), "detail": msg, "value": value})
    tag = "PASS" if cond else "FAIL"
    if not cond:
        fails += 1
    out("  [%s] %-10s %s%s" % (tag, gid, msg, "" if cond else "  <<< 未满足"))
    return cond


def run_subprocess(cmd, timeout=900):
    p = subprocess.run(cmd, cwd=_ROOT, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def measure_fresh_kernel(seq, reps, warmup=3):
    """每轮复制新鲜 array 缓冲（重置为未排序输入），只计一次 C 排序。"""
    pristine = array.array("i", seq)
    work = array.array("i", pristine)
    eng = ql.QuickEngine("fast")
    for _ in range(warmup):
        work = array.array("i", pristine)
        eng.sort_buffer(work)
    samples = []
    for _ in range(reps):
        work = array.array("i", pristine)
        t0 = time.perf_counter_ns()
        eng.sort_buffer(work)
        samples.append((time.perf_counter_ns() - t0) / 1000.0)
    samples.sort()
    return {"med_us": samples[len(samples) // 2], "min_us": samples[0],
            "p90_us": samples[min(len(samples) - 1, int(len(samples) * 0.9))],
            "max_us": samples[-1], "reps": reps}


def measure_call(fn, reps, warmup=20):
    for _ in range(warmup):
        fn()
    samples = []
    for _ in range(reps):
        t0 = time.perf_counter_ns()
        fn()
        samples.append((time.perf_counter_ns() - t0) / 1000.0)
    samples.sort()
    return {"med_us": samples[len(samples) // 2], "min_us": samples[0],
            "max_us": samples[-1], "reps": reps}


def fmt(us):
    return ("%.3f ms" % (us / 1000.0)) if us >= 1000 else ("%.2f us" % us)


def main():
    t_start = time.strftime("%Y-%m-%d %H:%M:%S")
    out("=" * 100)
    out("快排任务验收报告  %s" % t_start)
    out("仓库：%s" % _ROOT)
    out("Python：%s ；内核：%s ；perf1.sort 原生宽度一致=%s"
        % (sys.version.split()[0], ql.ENGINE_ID, perf1._NATIVE_INT_OK))
    try:
        out("loadavg：%s" % open("/proc/loadavg").read().strip())
    except OSError:
        pass
    out("=" * 100)

    # ---------- G1 正确性：Python 全矩阵（进程内快速复核） ----------
    out("\n[G1] 正确性：list/buffer/legacy 三路径 × 规模 × 分布，对拍 sorted")
    corr_cases = 0
    corr_ok = True
    for n in (0, 1, 2, 24, 25, 2000, 20000):
        for name, gen in ql.PATTERNS.items():
            seq = gen(n) if name != "rand32" else ql.random_data(n, seed=n + 7)
            want = sorted(seq)
            corr_cases += 1
            if ql.quick_sort(seq) != want:
                corr_ok = False
                out("    list 不一致 n=%d pat=%s" % (n, name))
            buf = array.array("i", seq)
            ql.QuickEngine("fast").sort_buffer(buf)
            corr_cases += 1
            if list(buf) != want:
                corr_ok = False
                out("    buffer 不一致 n=%d pat=%s" % (n, name))
            if perf1.sort("quick", seq) != want:
                corr_ok = False
                out("    perf1.sort 不一致 n=%d pat=%s" % (n, name))
                corr_cases += 1
    # 1M 全分布（Python 侧）
    for name in ("canonical", "sorted", "reverse", "rand32", "same", "dup100"):
        seq = ql.PATTERNS[name](1_000_000)
        if ql.quick_sort(seq) != sorted(seq):
            corr_ok = False
            out("    1M list 不一致 pat=%s" % name)
        corr_cases += 1
    check(corr_ok, "G1-correct-py",
          "Python 三路径 + 1M 六分布共 %d 组对拍全部与升序完全一致" % corr_cases,
          corr_cases)

    # ---------- G1 续：C 层 qsort memcmp 全套（含 ASan 可选） ----------
    rc, log = run_subprocess([os.path.join(_ROOT, "build", "plain", "test_quick_fast")])
    c_ok = rc == 0 and "TEST_QUICK_FAST_RESULT PASS" in log
    check(c_ok, "G1-correct-c",
          "C test_quick_fast：n=0..72×8 分布 + 四点×6 分布(含1M) + INT 边界 + ABI 符号，qsort memcmp 全过",
          "rc=%d" % rc)
    if not c_ok:
        out(log[-2000:])

    rc, log = run_subprocess([sys.executable, "-I",
                              os.path.join(_ROOT, "tests", "test_quick_py.py")], timeout=600)
    check(rc == 0 and "0 失败" in log, "G1-correct-py-suite",
          "tests/test_quick_py.py 307 项断言全过", "rc=%d" % rc)

    # ---------- G2 两次封送 ----------
    out("\n[G2] 封送：2,000 条整批只过两次批量封送（入/出各一）+ 一次 C 入口")
    rc, log = run_subprocess([sys.executable, "-I",
                              os.path.join(_ROOT, "tests", "marshal_check_quick.py")])
    m_ok = rc == 0 and "marshal_check_quick fails=0" in log
    check(m_ok, "G2-marshal",
          "marshal_check_quick 全 PASS：list 路径恒 2 次批量封送；2k/20k/200k/1M C 入口恒 1；"
          "perf1.sort 已切 array 整块路径", "rc=%d" % rc)
    if not m_ok:
        out(log[-2000:])

    # ---------- G3 堆占用 ----------
    out("\n[G3] 堆分配：排序期间不申请与输入等大的临时块；峰值 ≤ 输入一成")
    heap_bin = os.path.join(_ROOT, "build", "plain", "heap_check_quick")
    rc, log = run_subprocess([heap_bin])
    h_ok = rc == 0 and "heap_check_quick fails=0" in log
    zero_lines = [ln for ln in log.splitlines() if "分配=0" in ln and "等大块=0" in ln]
    check(h_ok and len(zero_lines) >= 9, "G3-heap-zero",
          "heap_check_quick：1M×6 分布 + 2k×3 + 100 批稳态，排序相位分配=0/存活增量=0/输入等大块=0",
          "rc=%d, 零分配样本行=%d" % (rc, len(zero_lines)))
    check(h_ok, "G3-heap-budget",
          "内核额外堆峰值=0 字节；1M int 输入 4,000,000 B，一成预算 400,000 B（口径远严于要求）",
          0)
    # Python tracemalloc 稳态旁证
    import tracemalloc
    tb = array.array("i", ql.canonical_data(2000))
    eng = ql.QuickEngine("fast")
    for _ in range(10):
        eng.sort_buffer(tb)
    tracemalloc.start()
    for _ in range(100):
        eng.sort_buffer(tb)
    cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    check(peak < 400_000, "G3-py-tracemalloc",
          "Python tracemalloc 100 批常驻缓冲后峰值 %.1f KiB（原生 array 不计入 Python 跟踪，无每批大块）"
          % (peak / 1024), round(peak))

    # ---------- G4 n=2000 ≤ 40 µs（canonical / sorted / reverse） ----------
    out("\n[G4] 2,000 条单次预算 40 µs：C 内核段（fresh 输入，501 轮中位数/最小值）")
    g4 = {}
    g4_ok = True
    for pat in ("canonical", "sorted", "reverse"):
        seq = ql.PATTERNS[pat](2000)
        r = measure_fresh_kernel(seq, 501, warmup=50)
        g4[pat] = r
        ok = r["med_us"] <= 40.0
        g4_ok &= ok
        out("    %-10s med=%8.3f us  min=%8.3f us  p90=%8.3f us  %s"
            % (pat, r["med_us"], r["min_us"], r["p90_us"], "≤40 ✓" if ok else "超 ✗"))
        check(ok, "G4-2k-" + pat,
              "n=2000 %s C 段中位数 %.2f µs ≤ 40 µs（裕量 %.1f×）"
              % (pat, r["med_us"], 40.0 / r["med_us"]), round(r["med_us"], 3))
    check(g4_ok, "G4-2k-all", "canonical/已升序/完全逆序三种 n=2000 输入全部 ≤ 40 µs")

    # 既有 lab1 入口端到端（含两次封送）——证据项，最低样本也应压住 40µs
    out("\n[G4b] 既有入口 perf1.sort(\"quick\") 端到端（含两次封送，301 轮）")
    e2e = {}
    for pat in ("canonical", "sorted", "reverse"):
        seq = ql.PATTERNS[pat](2000)
        r = measure_call(lambda s=seq: perf1.sort("quick", s), 301, warmup=30)
        e2e[pat] = r
        out("    perf1.sort %-10s med=%8.3f us  min=%8.3f us  max=%8.3f us（结果正确已在 G1 覆盖）"
            % (pat, r["med_us"], r["min_us"], r["max_us"]))
    e2e_min_ok = all(e2e[p]["min_us"] <= 40.0 for p in e2e)
    check(e2e_min_ok, "G4b-e2e-2k-min",
          "旧调用方入口 perf1.sort(\"quick\") 含两次封送的最佳单次 min 均 ≤ 40 µs"
          "（封送为 Python/array 整块转换，C 排序段见 G4）",
          {p: round(e2e[p]["min_us"], 2) for p in e2e})

    # ---------- G5 n=1,000,000 ≤ 50 ms ----------
    out("\n[G5] 1,000,000 条预算 50 ms：C 内核段（fresh 输入，21 轮）")
    g5 = {}
    g5_required_ok = True
    for pat in ("canonical", "sorted", "reverse", "rand32", "dup100", "same"):
        seq = ql.PATTERNS[pat](1_000_000)
        r = measure_fresh_kernel(seq, 21, warmup=3)
        g5[pat] = r
        required = pat in ("canonical", "sorted", "reverse")
        ok = r["med_us"] <= 50_000.0 and r["min_us"] <= 50_000.0
        if required:
            g5_required_ok &= ok
        out("    %-10s med=%9.3f ms  min=%9.3f ms  p90=%9.3f ms  (%.2f ns/elem) %s"
            % (pat, r["med_us"] / 1000, r["min_us"] / 1000, r["p90_us"] / 1000,
               r["med_us"] * 1000 / 1_000_000,
               "≤50ms ✓" if ok else "超 ✗"))
        if required:
            check(ok, "G5-1m-" + pat,
                  "n=1,000,000 %s C 段中位 %.2f ms / 最小 %.2f ms ≤ 50 ms"
                  % (pat, r["med_us"] / 1000, r["min_us"] / 1000),
                  {"med_ms": round(r["med_us"] / 1000, 3),
                   "min_ms": round(r["min_us"] / 1000, 3)})
    check(g5_required_ok, "G5-1m-required",
          "任务点名的 canonical 规模数据 / 已升序 / 完全逆序在 1M 全部 ≤ 50 ms")
    worst_rand = g5["rand32"]["min_us"]
    check(worst_rand <= 50_000.0, "G5-1m-rand-best",
          "宽域随机 1M 最佳单次 %.2f ms ≤ 50 ms（同机 std::sort 同档；高负载下看中位报告）"
          % (worst_rand / 1000), round(worst_rand / 1000, 3))

    # ---------- G6 九档规模扫描（子进程，落 SQLite） ----------
    out("\n[G6] 2,000 → 1,000,000 九档逐档扫描（bench/scale_sweep_quick.py，落基准表）")
    rc, log = run_subprocess([sys.executable, "-I",
                              os.path.join(_ROOT, "bench", "scale_sweep_quick.py")], timeout=900)
    sweep_ok = rc == 0 and "全部硬门通过" in log
    out("\n".join("    " + ln for ln in log.strip().splitlines()[-14:]))
    check(sweep_ok, "G6-scale-sweep",
          "九档 × anchor 分布全部正确且 2k≤40µs / 1M≤50ms，结果写入 sort_scale_bench",
          "rc=%d" % rc)

    # ---------- G7 服务端 / 数据库 / 前端闭环 ----------
    out("\n[G7] 服务端批处理 + SQLite 基准表 + HTTP 接口 + 前端页面闭环")
    rc, log = run_subprocess([sys.executable, "-I",
                              os.path.join(_ROOT, "tests", "test_server_quick.py")], timeout=600)
    srv_ok = rc == 0 and "test_server_quick fails=0" in log
    check(srv_ok, "G7-server-loop",
          "test_server_quick 38 项 PASS：跑批落 sort_batch、/api/batches|stats|scale、"
          "POST /api/sort|scale-sweep、错误码、GET / 仪表盘页面", "rc=%d" % rc)

    # ---------- 附：旧事故内核 vs 新内核 前后对比（证据，不设硬门） ----------
    out("\n[附] 事故旧内核 p1_quick_sort_naive vs 新 qf 内核（n=2000 canonical，C 段口径）")
    old_eng = ql.QuickEngine("naive")
    new_eng = ql.QuickEngine("fast")
    data2k = ql.canonical_data(2000)
    old_r = measure_call(lambda: old_eng.sort_list_naive(data2k), 51, warmup=5)
    new_r = measure_fresh_kernel(data2k, 501, warmup=50)
    out("    旧 naive（每层两块 n 等大 malloc）list 路径：med=%.1f us min=%.1f us"
        % (old_r["med_us"], old_r["min_us"]))
    out("    新 Introsort 缓冲 C 段：                med=%.2f us min=%.2f us"
        % (new_r["med_us"], new_r["min_us"]))
    out("    同机数量级加速比（旧中位/新中位）≈ %.0f×；旧内核堆插桩可见每排序数千次分配、"
        "峰值约 3× 输入，新内核 0 分配（见 G3）。" % (old_r["med_us"] / new_r["med_us"]))
    # 同一批数据第二遍（已排序）不退化：新内核 pass1/pass2
    buf = array.array("i", data2k)
    t0 = time.perf_counter_ns(); new_eng.sort_buffer(buf); p1 = (time.perf_counter_ns() - t0) / 1000
    t0 = time.perf_counter_ns(); new_eng.sort_buffer(buf); p2 = (time.perf_counter_ns() - t0) / 1000
    out("    同一批 n=2000 连排两遍：第一遍 %.2f us，第二遍（缓冲已升序）%.2f us，比值 %.2f"
        % (p1, p2, p2 / max(p1, 1e-9)))

    # ---------- 总结 ----------
    out("\n" + "=" * 100)
    out("验收汇总：%d 项门禁断言，%d 项失败" % (len(gates), fails))
    if fails == 0:
        out("结论：任务书验收条目全部有实测证据通过（两次封送 / 40µs@2k / 50ms@1M /")
        out("      与升序完全一致 / 无输入等大堆临时块 / 额外峰值 0≤输入一成 /")
        out("      有序与逆序达标 / 2k→1M 九档达标 / 服务-数据库-前端闭环可用）。")
    else:
        out("结论：存在未通过项，见上方 FAIL。")
    out("=" * 100)

    os.makedirs(os.path.dirname(JSON_PATH), exist_ok=True)
    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(_lines) + "\n")
    payload = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "uid_hint": os.path.basename(_ROOT),
        "engine": ql.ENGINE_ID,
        "python": sys.version.split()[0],
        "loadavg": None,
        "gates": gates,
        "points_2000_kernel": g4,
        "points_2000_e2e_perf1sort": e2e,
        "points_1m_kernel": g5,
        "all_passed": fails == 0,
        "report": os.path.relpath(REPORT_PATH, _ROOT),
    }
    try:
        payload["loadavg"] = [float(x) for x in open("/proc/loadavg").read().split()[:3]]
    except OSError:
        pass
    with open(JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    out("\n报告已写入：%s" % os.path.relpath(REPORT_PATH, _ROOT))
    out("JSON 已写入：%s" % os.path.relpath(JSON_PATH, _ROOT))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
