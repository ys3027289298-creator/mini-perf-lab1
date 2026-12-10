"""把题面叙事的标准批次与验收指标写入 data/perf_lab.db。

用法：python3 -m server.seed [--reset]
- 标准批次：n=2000 classic k=10（头条）若干批 + 100 / 20000 / 全相同 /
  极值 / 随机等分布，每批结果落 kth_records（前端“每批取到的值”）；
- 指标：若 artifacts/accept_kth.json 存在（先跑过 make accept），导入 C 门；
  再跑一遍 Python 绑定口径基准写入 py_* 指标。
"""
import argparse
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from server import db, service, benchmark  # noqa: E402


def seed_canonical(reset=False, run_bench=True):
    if reset and os.path.exists(db.DB_PATH):
        db.reset_connection()
        os.remove(db.DB_PATH)
    db.init_db()

    if db.count_records() > 0 and not reset:
        print("数据库已有 %d 条记录，跳过标准批次（--reset 可重建）" % db.count_records())
    else:
        jobs = []
        # 头条叙事：2000 条 classic，k=10，连跑 6 批（对应前端一次“整批”）
        for _ in range(6):
            jobs.append((service.generate_data(2000, "classic"), 10, "classic"))
        # 边界与各档规模
        jobs.append((service.generate_data(100, "random", seed=1), 10, "random"))
        jobs.append((service.generate_data(20000, "classic"), 10, "classic-20k"))
        jobs.append((service.generate_data(2000, "equal"), 10, "equal"))
        jobs.append((service.generate_data(2000, "extremes"), 10, "extremes"))
        jobs.append((service.generate_data(2000, "sorted"), 10, "sorted"))
        jobs.append((service.generate_data(2000, "dups"), 10, "dups"))
        # 两端边界 k=0 / k=n-1
        jobs.append((service.generate_data(2000, "random", seed=2), 0, "random-k0"))
        jobs.append((service.generate_data(2000, "random", seed=3), 1999, "random-kmax"))

        out = service.run_batch_request(jobs, source="seed",
                                       note="canonical narrative batches")
        print("标准批次已落库：run_id=%s，%d 批，engine=%s，wall=%.2f ms"
              % (out["run_id"], len(jobs), out["report"]["engine"],
                 out["wall_ns"] / 1e6))
        for i, r in enumerate(out["report"]["results"]):
            print("  #%02d %-14s n=%-6d k=%-4d value=%-12d native=%s ns"
                  % (i, jobs[i][2], r["n"], r["k"], r["value"], r["ns"]))

    # C 权威门指标（来自 make accept 的 JSON）
    c_rows = benchmark.accept_json_metrics()
    if c_rows:
        db.insert_metrics(c_rows)
        print("导入 C 验收指标 %d 条（artifacts/accept_kth.json）" % len(c_rows))
    else:
        print("未找到 artifacts/accept_kth.json；先 `make accept` 可导入权威 C 门指标")

    # Python 绑定口径基准（启动自动播种时跳过，避免阻塞监听；make seed-db 全量跑）
    if run_bench:
        metrics, summary = benchmark.run_python_benchmark(save=True)
        print("Python 基准：n100=%.3f us n2000=%.3f us n1m=%.3f ms speedup=%.0fx "
              "correctness=%s cases=%d"
              % (summary["n100_us"], summary["n2000_us"], summary["n1m_ms"],
                 summary["speedup_x"], summary["correctness_ok"], summary["cases"]))
    else:
        print("跳过 Python 基准（run_bench=False）；需要时运行 make seed-db 或页面按钮")
    print("DB:", db.DB_PATH)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="删除旧库后重建")
    args = ap.parse_args()
    seed_canonical(reset=args.reset)


if __name__ == "__main__":
    main()
