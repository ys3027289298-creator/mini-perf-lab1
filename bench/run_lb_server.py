# -*- coding: utf-8 -*-
"""启动下界索引服务演示：先用一万次查询压出基准表记录，再起 HTTP + 前端。

用法：
    python3 -I bench/run_lb_server.py                       # 默认 10000 次种子查询，端口 8010
    python3 -I bench/run_lb_server.py --port 8020 --seed 2000
    python3 -I bench/run_lb_server.py --db /tmp/lb.db --no-seed

接口：
    GET  /health         健康检查
    GET  /api/table      基准表
    GET  /api/queries    最近落点记录
    GET  /api/stats      聚合 + 落点直方图
    POST /api/query      {"key": int}
    POST /api/batch      {"keys": [...]}
    GET  /               前端页面
"""
import argparse
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))

import lb_server as srv  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8010)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--db", default=os.path.join(_ROOT, "build", "lb_query.db"))
    ap.add_argument("--seed", type=int, default=10000,
                    help="启动时以整批方式写入的查询条数（0 表示不播种）")
    ap.add_argument("--no-seed", action="store_true")
    args = ap.parse_args()

    store = srv.QueryStore(args.db)
    service = srv.LBQueryService(store, table=srv.default_table(2000),
                                 table_name="mod37_sorted_2000")

    if args.seed > 0 and not args.no_seed:
        out = service.seed(n_queries=args.seed)
        print("种子批次 #%d：%d 个 key 整批完成，C 批量 %.1f ms，"
              "摊薄 %.2f ns/query，落库 %d 行"
              % (out["batch_no"], out["m"], out["total_ns"] / 1e6,
                 out["ns_per_query"], out["rows_logged"]))

    st = store.stats()
    print("基准表：%s" % os.path.abspath(args.db))
    print("累计记录：%s 条查询 / %s 批；平均调用延迟 %.0f ns；落在末尾 %s 次"
          % (st["queries"], st["batches"],
             st["avg_ns"] or 0, st["at_end"]))

    httpd = srv.make_server(store, service, host=args.host, port=args.port)
    print("\n服务已启动：http://%s:%d/" % (args.host, httpd.server_address[1]))
    print("  前端页面   GET /")
    print("  最近落点   GET /api/queries?limit=50")
    print("  聚合统计   GET /api/stats")
    print("  单次查询   curl -X POST http://%s:%d/api/query -H 'Content-Type: application/json' -d '{\"key\":500}'"
          % (args.host, httpd.server_address[1]))
    print("Ctrl-C 退出")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n关闭服务…")
        httpd.shutdown()
    finally:
        service.close()


if __name__ == "__main__":
    main()
