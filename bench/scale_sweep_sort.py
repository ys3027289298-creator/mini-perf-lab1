# -*- coding: utf-8 -*-
"""四点规模扫描：2,000 / 20,000 / 200,000 / 1,000,000。

每档 warmup + 多次迭代取中位数/最小值（C 排序段口径，计时区外重置数据），
结果写入 SQLite 基准表 sort_scale_bench（与服务端同一个 build/sort_bench.db），
并把完整报告写到 artifacts/scale_sweep_sort.json。

运行：python3 -I bench/scale_sweep_sort.py [--kind canonical] [--port 未用]
任一硬预算不过则退出码非 0。
"""
import argparse
import json
import os
import platform
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))

import sort_lab as sl  # noqa: E402
import server as srv  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(_ROOT, "build", "sort_bench.db"))
    ap.add_argument("--kind", default="canonical", choices=sl.KINDS)
    ap.add_argument("--json", default=os.path.join(_ROOT, "artifacts",
                                                    "scale_sweep_sort.json"))
    args = ap.parse_args()

    print("四点规模扫描（分布=%s，引擎=%s）" % (args.kind, sl.ENGINE_ID))
    print("环境：%s Python %s load %s" % (platform.platform(),
                                        sys.version.split()[0], os.getloadavg()))
    store = srv.SortStore(args.db)
    service = srv.SortService(store)
    rows = service.run_scale_sweep(list(sl.POINTS), kind=args.kind)

    print("\n%10s | %12s | %12s | %9s | %10s | %s"
          % ("n", "median", "min", "ns/elem", "budget", "判定"))
    all_pass = True
    for r in rows:
        budget = ("%.0f us" % r["budget_us"]) if r["budget_us"] is not None else "—"
        verdict = "PASS" if r["passed"] else "FAIL"
        all_pass &= bool(r["passed"])
        med = ("%.3f ms" % (r["med_us"] / 1000.0)) if r["med_us"] >= 1000 \
            else ("%.2f us" % r["med_us"])
        mn = ("%.3f ms" % (r["min_us"] / 1000.0)) if r["min_us"] >= 1000 \
            else ("%.2f us" % r["min_us"])
        print("%10d | %12s | %12s | %9.2f | %10s | %s（%d 次）"
              % (r["n"], med, mn, r["ns_per_elem"], budget, verdict, r["reps"]))

    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "uid": os.environ.get("FEEDBACK_JOB_UID", "reczz28jsiSmkNpS"),
        "engine": sl.ENGINE_ID,
        "kind": args.kind,
        "db": os.path.abspath(args.db),
        "loadavg": [round(x, 2) for x in os.getloadavg()],
        "rows": rows,
        "all_passed": all_pass,
    }
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    with open(args.json, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print("\n已落库：%s（sort_scale_bench）" % os.path.abspath(args.db))
    print("报告：%s" % args.json)
    print("SCALE_SWEEP_RESULT %s" % ("PASS" if all_pass else "FAIL"))
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
