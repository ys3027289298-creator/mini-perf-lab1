# -*- coding: utf-8 -*-
"""可运行的批处理服务演示：跑若干批排序、落基准表、起 HTTP 接口。

用法：
    python3 -I bench/run_server.py                # 默认 2000 条 × 8 批
    python3 -I bench/run_server.py --n 20000 --batches 4 --port 8000

接口：
    GET /health             健康检查
    GET /benchmarks?limit=  最近每批耗时
    GET /stats              聚合统计
"""
import argparse
import array
import os
import random
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import server as srv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=2000)
    ap.add_argument("--batches", type=int, default=8)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--db", default=os.path.join(_HERE, "..", "build", "sortbench.db"))
    ap.add_argument("--algo", default="radix", choices=["radix", "introsort"])
    args = ap.parse_args()

    store = srv.BenchmarkStore(args.db)
    svc = srv.SortService(store, algorithm=args.algo)
    rng = random.Random(2026)

    print(f"跑 {args.batches} 批，每批 n={args.n}，算法={args.algo}")
    for b in range(args.batches):
        data = [rng.randrange(-1000, 1000) for _ in range(args.n)]
        # 主路径：数据落地到常驻 array，零拷贝排序
        buf = array.array("i", data)
        out = svc.run_buffer_batch(buf)
        assert list(buf) == sorted(data)
        print(f"  批 {out['batch_no']:2d}: n={out['n']:7d}  "
              f"耗时={out['elapsed_us']:9.2f} us  row={out['id']}")

    st = store.stats()
    print(f"\n聚合：{st['batches']} 批 / {st['total_rows']} 行，"
          f"平均 {st['avg_us']:.2f} us，最小 {st['min_us']:.2f}，最大 {st['max_us']:.2f}")
    print(f"基准表：{os.path.abspath(args.db)}")

    httpd = srv.make_server(store, host="127.0.0.1", port=args.port)
    print(f"\nHTTP 服务已启动：http://127.0.0.1:{args.port}/benchmarks?limit=20")
    print("Ctrl-C 退出")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        httpd.shutdown()


if __name__ == "__main__":
    main()
