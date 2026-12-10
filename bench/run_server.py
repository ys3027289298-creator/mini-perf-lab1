# -*- coding: utf-8 -*-
"""可运行的采样洗牌服务演示：跑若干批确定性洗牌、种子/条数落采样表、起 HTTP 仪表盘。

用法：
    python3 -I bench/run_server.py                 # 默认 2000 条 × 8 批，端口 8000
    python3 -I bench/run_server.py --n 100000 --batches 4 --port 8011
    python3 -I bench/run_server.py --seed-base 20261211

每批种子 = --seed-base + 批次号；种子随采样表落库，同种子重跑结果可复现。
接口：
    GET  /health          健康检查
    GET  /samples?limit=  最近每批的种子与打面条数
    GET  /stats           聚合（批数/累计打乱条数/种子数/耗时）
    POST /samples         触发一批（JSON: {"n":2000,"seed":123} 或 {"data":[...]}）
    GET  /                前端仪表盘 bench/index.html
"""
import argparse
import array
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import server as srv  # noqa: E402


def budget_us(n):
    """需求预算按线性折算：2000 条 10us => 每条 0.005us（1M 即 10ms）。"""
    return n / 200.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=2000)
    ap.add_argument("--batches", type=int, default=8)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--db", default=os.path.join(_HERE, "..", "build", "sample.db"))
    ap.add_argument("--seed-base", type=int, default=20261211)
    ap.add_argument("--sample-k", type=int, default=0,
                    help="打乱后抽取前 k 条落采样记录；0 表示整批打乱不抽取")
    args = ap.parse_args()

    store = srv.SamplingStore(args.db)
    svc = srv.SamplingService(store)
    k = args.sample_k or None

    print(f"跑 {args.batches} 批采样洗牌，每批 n={args.n}，"
          f"种子基数={args.seed_base}，采样 k={k or '整批'}")
    for b in range(1, args.batches + 1):
        seed = args.seed_base + b
        data = srv.demo_data(args.n, batch_hint=b)
        # 主路径：数据落地常驻 array，零额外封送原地洗牌
        buf = array.array("i", data)
        out = svc.run_buffer_batch(buf, seed, sample_k=k)
        assert sorted(buf) == sorted(data), f"第 {b} 批排列校验失败"
        budget = budget_us(args.n)
        flag = "✓" if out["elapsed_us"] <= budget else "✗超预算"
        print(f"  批 {out['batch_no']:2d}: seed={out['seed_hex']} n={out['n']:7d} "
              f"shuffled={out['shuffled']:7d} elapsed={out['elapsed_us']:9.2f} us "
              f"(预算 {budget:8.2f} us {flag}) row={out['id']}")

    st = store.stats()
    print(f"\n采样表聚合：{st['batches']} 批 / 累计打乱 {st['total_shuffled']} 条 / "
          f"不同种子 {st['distinct_seeds']} 个")
    print(f"洗牌耗时 avg={st['avg_us']:.2f} us min={st['min_us']:.2f} "
          f"max={st['max_us']:.2f}")
    print(f"采样表（sqlite）：{os.path.abspath(args.db)}")

    httpd = srv.make_server(store, host=args.host, port=args.port, service=svc)
    url = f"http://{args.host}:{args.port}/"
    print(f"\nHTTP 服务已启动：{url} （仪表盘）")
    print(f"  接口：{url}samples?limit=20  {url}stats  {url}health")
    print("  也可 POST " + url + "samples ，JSON 如 {\"n\":2000,\"seed\":20261211}")
    print("Ctrl-C 退出")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        httpd.shutdown()


if __name__ == "__main__":
    main()
