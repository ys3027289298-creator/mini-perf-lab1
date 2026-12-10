# -*- coding: utf-8 -*-
"""从基准表取数给前端：前端通过 server.py 的 HTTP 接口读，
这个脚本用于命令行核对/导出同一份表。"""
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

from benchmark_store import BenchmarkStore, DB_PATH


def latest_per_size(store, limit=100):
    """每个 (n_a, n_b) 规模取最近一次，按合计条数升序。"""
    rows = store.recent(limit)
    latest = {}
    for r in rows:
        latest[(r["n_a"], r["n_b"])] = r
    return [latest[k] for k in sorted(latest, key=lambda k: (k[0] + k[1], k))]


def main():
    if not os.path.exists(DB_PATH):
        print(json.dumps({"batches": [], "error": "基准表还不存在，先跑 make bench"},
                         ensure_ascii=False, indent=2))
        return 0
    store = BenchmarkStore(DB_PATH)
    payload = {
        "stats": store.stats(),
        "batches": [
            dict(batch_no=r["batch_no"], n_a=r["n_a"], n_b=r["n_b"], n=r["n"],
                 elapsed_us=r["elapsed_us"],
                 marshal_in_us=r["marshal_in_us"],
                 marshal_out_us=r["marshal_out_us"], created_at=r["created_at"])
            for r in latest_per_size(store)
        ],
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
