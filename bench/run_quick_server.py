# -*- coding: utf-8 -*-
"""可运行的快排批处理服务演示：跑若干批排序 -> 落 SQLite 基准表 -> 起 HTTP 仪表盘。

用法：
    python3 -I bench/run_quick_server.py                      # 默认 2000 条 × 8 批，端口 8000
    python3 -I bench/run_quick_server.py --n 100000 --batches 3 --port 8010
    python3 -I bench/run_quick_server.py --once               # 只跑批不起服务（供脚本/冒烟）

接口：
    GET  /                      前端仪表盘（每批排了多久）
    GET  /health                健康检查
    GET  /api/batches?limit=    每批记录（别名 /batches、/api/benchmarks）
    GET  /api/stats             聚合统计
    GET  /api/scale             逐档规模基准
    POST /api/sort              触发一批：{"n":2000,"pattern":"sorted"} 或 {"data":[...]}
    POST /api/scale-sweep       逐档扫描落库
"""
import argparse
import array
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import server as srv  # noqa: E402
import quick_lab as ql  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=2000, help="每批条数")
    ap.add_argument("--pattern", default="canonical",
                    choices=sorted(ql.PATTERNS.keys()))
    ap.add_argument("--batches", type=int, default=8)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--db", default=os.path.join(_HERE, "..", "build", "quick_bench.db"))
    ap.add_argument("--kernel", default="fast", choices=["fast", "abi", "naive"])
    ap.add_argument("--once", action="store_true", help="只跑演示批并落库，不起 HTTP 服务")
    args = ap.parse_args()

    db_path = os.path.abspath(args.db)
    store = srv.SortStore(db_path)
    svc = srv.SortService(store, kernel=args.kernel)

    print("跑 %d 批快排：每批 n=%d pattern=%s，引擎=%s"
          % (args.batches, args.n, args.pattern, ql.ENGINE_ID))
    for b in range(args.batches):
        data = srv.demo_data(args.n, args.pattern, batch_hint=b)
        out = svc.run_batch(data, pattern="%s#%d" % (args.pattern, b), check=True)
        print("  批 #%2d: n=%7d %-14s C耗时=%9.3f us 端到端=%9.3f us "
              "封送 in/out=%6.2f/%6.2f us row=%d 正确=%s"
              % (out["batch_no"], out["n"], out["pattern"], out["elapsed_us"],
                 out["total_us"], out["marshal_in_us"], out["marshal_out_us"],
                 out["id"], "OK" if out["correct"] else "FAIL"))
        if not out["correct"]:
            raise SystemExit("演示批排序正确性自检失败")

    st = store.stats()
    print("\n基准表聚合：批数=%s 累计排序=%s 条 正确批=%s 平均 C 耗时=%.3f us "
          "最小=%.3f 最大=%.3f"
          % (st["batches"], int(st["total_rows"]), st["correct_batches"],
             st["avg_us"], st["min_us"], st["max_us"]))
    print("数据库：%s（表 sort_batch / sort_scale_bench）" % db_path)

    if args.once:
        print("\n--once：演示批已落库，未启动 HTTP 服务。")
        return

    httpd = srv.make_server(store, host=args.host, port=args.port, service=svc)
    print("\nHTTP 仪表盘：http://%s:%d/" % (args.host, args.port))
    print("接口：/api/batches  /api/stats  /api/scale ；POST /api/sort")
    print("Ctrl-C 退出")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
        httpd.shutdown()


if __name__ == "__main__":
    main()
