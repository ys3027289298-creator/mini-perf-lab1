# -*- coding: utf-8 -*-
"""归并排序验收基准：两千 / 两万 / 二十万 / 一百万 四个点。

每个点核查：
  - 整批只过两次封送（进一次、出一次）
  - 结果与升序完全一致
  - 重跑一次结果一样（确定性）
  - C 侧排一次耗时（两千 <= 40us，一百万 <= 50ms）
  - 端到端耗时（含两次封送），仅报告

耗时落 sqlite 基准表 bench/benchmark.db（表 benchmark_batch），
前端按接口取数见 bench/report.py。
"""
import array
import ctypes
import json
import os
import random
import sqlite3
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1

SIZES = [2000, 20000, 200000, 1000000]
BUDGET_C = {2000: 40e-6, 1000000: 50e-3}  # C 侧排一次的硬指标
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "benchmark.db")


def gen(n, seed=20261210):
    rng = random.Random(seed)
    return [rng.randrange(-10**6, 10**6) for _ in range(n)]


def time_c_sort(data, n):
    """只计 C 侧 p1_merge_sort：缓冲常驻，每趟用 memmove 复原，不过封送。"""
    raw = array.array("i", data).tobytes()
    work = (ctypes.c_int * n)()
    lib = perf1._LIB.p1_merge_sort
    reps = max(3, min(2000, int(0.3 / max(1e-6, n * 2e-8))))
    ts = []
    for _ in range(reps):
        ctypes.memmove(work, raw, n * 4)
        t0 = time.perf_counter()
        lib(work, n)
        ts.append(time.perf_counter() - t0)
    ts.sort()
    return ts[len(ts) // 2]  # 中位数


def time_e2e(data, reps=7):
    ts = []
    for _ in range(reps):
        t0 = time.perf_counter()
        perf1.sort("merge", data)
        ts.append(time.perf_counter() - t0)
    ts.sort()
    return ts[len(ts) // 2]


def count_crossings(data):
    """包一层计数器，核实整批恰好进一次、出一次。"""
    calls = {"in": 0, "out": 0}
    orig_in, orig_out = perf1._marshal_in, perf1._marshal_out
    perf1._marshal_in = lambda s: (calls.__setitem__("in", calls["in"] + 1), orig_in(s))[1]
    perf1._marshal_out = lambda b: (calls.__setitem__("out", calls["out"] + 1), orig_out(b))[1]
    try:
        perf1.sort("merge", data)
    finally:
        perf1._marshal_in, perf1._marshal_out = orig_in, orig_out
    return calls


def init_db(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS benchmark_batch(
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             ts TEXT NOT NULL,
             algo TEXT NOT NULL,
             n INTEGER NOT NULL,
             c_seconds REAL NOT NULL,
             e2e_seconds REAL NOT NULL,
             budget_seconds REAL,
             ok INTEGER NOT NULL)"""
    )


def main():
    conn = sqlite3.connect(DB_PATH)
    init_db(conn)
    all_ok = True
    rows = []
    for n in SIZES:
        data = gen(n)
        expected = sorted(data)

        got = perf1.sort("merge", data)
        correct = got == expected
        deterministic = perf1.sort("merge", data) == got
        crossings = count_crossings(data)
        two_crossings = crossings == {"in": 1, "out": 1}

        c_t = time_c_sort(data, n)
        e2e_t = time_e2e(data)
        budget = BUDGET_C.get(n)
        ok = correct and deterministic and two_crossings and (budget is None or c_t <= budget)
        all_ok &= ok

        conn.execute(
            "INSERT INTO benchmark_batch(ts,algo,n,c_seconds,e2e_seconds,budget_seconds,ok)"
            " VALUES(datetime('now'),?,?,?,?,?,?)",
            ("merge", n, c_t, e2e_t, budget, int(ok)),
        )
        rows.append(dict(n=n, c_us=c_t * 1e6, e2e_us=e2e_t * 1e6,
                         budget_us=(budget * 1e6 if budget else None),
                         correct=correct, deterministic=deterministic,
                         crossings=crossings, ok=ok))
        print(f"n={n:>8d}  C侧 {c_t*1e6:10.1f} us  端到端 {e2e_t*1e6:10.1f} us"
              f"  预算 {('%.0f us' % (budget*1e6)) if budget else '   -  '}"
              f"  正确={correct} 可复现={deterministic} 封送={crossings['in']}进{crossings['out']}出"
              f"  {'达标' if ok else '不达标'}")
    conn.commit()
    conn.close()
    print(json.dumps({"algo": "merge", "points": rows, "all_ok": all_ok}, ensure_ascii=False))
    print("基准表 ->", DB_PATH)
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
