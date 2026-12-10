# -*- coding: utf-8 -*-
"""可运行的旋转批处理服务演示：跑若干批左转 -> 落 SQLite 基准表 -> 起 HTTP 仪表盘。

用法：
    python3 -I bench/run_rotate_server.py                      # 默认 2000 条 × 8 批，k=5，端口 8000
    python3 -I bench/run_rotate_server.py --n 100000 --k 0 --batches 3 --port 8010
    python3 -I bench/run_rotate_server.py --once               # 只跑批不起服务（供脚本/冒烟）

接口：
    GET  /                      前端仪表盘（每批转了多少条）
    GET  /health                健康检查
    GET  /api/batches?limit=    每批记录（别名 /batches、/benchmarks）
    GET  /api/stats             聚合统计
    GET  /api/scale             逐档规模基准
    POST /api/rotate            触发一批：{"n":2000,"k":5} 或 {"data":[...]}
"""
import argparse
import array
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import server as srv  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=2000, help="每批条数")
    ap.add_argument("--k", type=int, default=5, help="左转位数")
    ap.add_argument("--batches", type=int, default=8)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--db", default=os.path.join(_HERE, "..", "build", "rotate_bench.db"))
    ap.add_argument("--algo", default="fast", choices=["fast", "cycle", "reverse"])
    ap.add_argument("--once", action="store_true", help="只跑演示批并落库，不起 HTTP 服务")
    args = ap.parse_args()

    db_path = os.path.abspath(args.db)
    store = srv.RotateStore(db_path)
    svc = srv.RotateService(store, algo=args.algo)

    print("跑 %d 批左转：每批 n=%d k=%d，引擎=%s" %
          (args.batches, args.n, args.k, srv.ALGO_ID))
    for b in range(args.batches):
        data = srv.demo_data(args.n, batch_hint=b)
        buf = array.array("i", data)  # 主路径：入站数据已在原生缓冲
        out = svc.run_buffer_batch(buf, args.k)
        # 与公式参考核对边界位置（服务端闭环自检）：左转 k 后
        # result[0] == data[k]，result[-1] == data[k-1]（k 规范化且非 0）。
        k_norm = out["k_norm"]
        if args.n == 0:
            ok = True
        elif k_norm == 0:
            ok = list(buf) == data
        else:
            ok = buf[0] == data[k_norm] and buf[-1] == data[k_norm - 1]
        print("  批 #%2d: n=%7d k_norm=%2d  C耗时=%9.3f us  row=%d  自检=%s"
              % (out["batch_no"], out["n"], out["k_norm"], out["elapsed_us"],
                 out["id"], "OK" if ok else "FAIL"))
        if not ok:
            raise SystemExit("演示批旋转自检失败")

    st = store.stats()
    print("\n基准表聚合：批数=%s 累计旋转=%s 条 平均=%.3f us 最小=%.3f 最大=%.3f"
          % (st["batches"], int(st["total_rotated"]), st["avg_us"],
             st["min_us"], st["max_us"]))
    print("数据库：%s（表 rotate_batch / rotate_scale_bench）" % db_path)

    if args.once:
        print("\n--once：演示批已落库，未启动 HTTP 服务。")
        return

    httpd = srv.make_server(store, host=args.host, port=args.port, service=svc)
    print("\nHTTP 仪表盘：http://%s:%d/" % (args.host, args.port))
    print("接口：/api/batches  /api/stats  /api/scale ；POST /api/rotate")
    print("Ctrl-C 退出")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
        httpd.shutdown()


if __name__ == "__main__":
    main()
