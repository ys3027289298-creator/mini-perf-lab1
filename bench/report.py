# -*- coding: utf-8 -*-
"""给前端的取数接口：从基准表读每批耗时，输出 JSON。

用法：python3 bench/report.py          # 每个 n 取最近一次
"""
import json
import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "benchmark.db")


def latest_per_size(db_path=DB_PATH):
    conn = sqlite3.connect(db_path)
    rows = conn.execute(
        """SELECT n, c_seconds, e2e_seconds, budget_seconds, ok, ts
           FROM benchmark_batch b
           WHERE ts = (SELECT MAX(ts) FROM benchmark_batch WHERE n = b.n AND algo = b.algo)
             AND algo = 'merge'
           ORDER BY n"""
    ).fetchall()
    conn.close()
    return [
        dict(n=n, c_us=c * 1e6, e2e_us=e * 1e6,
             budget_us=(b * 1e6 if b is not None else None), ok=bool(ok), ts=ts)
        for n, c, e, b, ok, ts in rows
    ]


if __name__ == "__main__":
    print(json.dumps({"algo": "merge", "batches": latest_per_size()}, ensure_ascii=False, indent=2))
