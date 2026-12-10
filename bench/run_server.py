# -*- coding: utf-8 -*-
"""批处理分割服务演示：跑若干批、计时落基准表、起 HTTP 接口给前端看。

用法：
    python3 -I bench/run_server.py                  # 默认 2000 条 × 8 批
    python3 -I bench/run_server.py --n 20000 --batches 4 --port 8000

接口：
    GET /health             健康检查
    GET /benchmarks?limit=  最近每批的条数、基准、小于基准个数、分割耗时
    GET /stats              聚合统计
    GET /                   前端页面（bench/index.html）
"""
import argparse
import os
import random
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import server as srv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=2000)
    ap.add_argument("--batches", type=int, default=8)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--db", default=os.path.join(_HERE, "..", "build", "splitbench.db"))
    ap.add_argument("--seed", type=int, default=2026)
    args = ap.parse_args()

    store = srv.BenchmarkStore(args.db)
    svc = srv.SplitService(store)
    rng = random.Random(args.seed)

    print(f"跑 {args.batches} 批，每批 n={args.n}")
    for _ in range(args.batches):
        data = [rng.randrange(-10 ** 9, 10 ** 9) for _ in range(args.n)]
        pivot = rng.randrange(-10 ** 9, 10 ** 9)

        # 主路径：数据批量封送进常驻 work 缓冲，原地分割，两半留在原生内存。
        # 缓冲跨批复用，稳态每批只有一次 memcpy 进、一次 C 分割、一次整块出。
        out = svc.run_batch(data, pivot)
        assert out["nless"] == sum(1 for v in data if v < pivot)
        assert all(v < pivot for v in out["less"])
        assert all(v >= pivot for v in out["ge"])
        print(f"  批 {out['batch_no']:2d}: n={out['n']:7d}  "
              f"nless={out['nless']:7d}  分割={out['elapsed_us']:9.2f} us  row={out['id']}")

    st = store.stats()
    print(f"\n聚合：{st['batches']} 批 / {st['total_rows']} 行，"
          f"平均 {st['avg_us']:.2f} us，最小 {st['min_us']:.2f}，最大 {st['max_us']:.2f}")
    print(f"基准表：{os.path.abspath(args.db)}")

    httpd = srv.make_server(store, host="127.0.0.1", port=args.port)
    print(f"\nHTTP 服务已启动：http://127.0.0.1:{args.port}/")
    print("Ctrl-C 退出")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        httpd.shutdown()


if __name__ == "__main__":
    main()
