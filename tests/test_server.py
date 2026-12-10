# -*- coding: utf-8 -*-
"""服务端闭环测试：跑批 -> 落基准表 -> HTTP 接口读出。"""
import json
import os
import random
import sys
import tempfile
import threading
import urllib.request

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import server as srv


def get(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    rng = random.Random(99)
    tmp = tempfile.mkdtemp(prefix="sortbench_")
    db = os.path.join(tmp, "bench.db")
    store = srv.BenchmarkStore(db)
    svc = srv.SortService(store, algorithm="radix")

    # 跑 5 批，规模递增
    sizes = [2000, 2000, 5000, 20000, 2000]
    for i, n in enumerate(sizes, 1):
        data = [rng.randrange(-1000, 1000) for _ in range(n)]
        out = svc.run_batch(data)
        assert out["result"] == sorted(data), f"第 {i} 批结果错误"
        print(f"批 {i}: n={n:6d} 排序={out['elapsed_us']:9.2f} us  "
              f"封送入={out['marshal_in_us']:8.2f} 出={out['marshal_out_us']:8.2f}  row={out['id']}")

    # 直接查库
    rows = store.recent(10)
    assert len(rows) == 5, f"基准表应有 5 行，实际 {len(rows)}"
    assert rows[0]["batch_no"] == 5, "recent 应按 id 倒序"
    print("\n基准表最近记录（倒序）：")
    for r in rows:
        print(f"  id={r['id']} batch={r['batch_no']} n={r['n']:6d} "
              f"{r['algorithm']:7s} {r['elapsed_us']:9.2f} us")

    stats = store.stats()
    assert stats["batches"] == 5 and stats["total_rows"] == sum(sizes)
    print(f"\n聚合：批数={stats['batches']} 总行数={stats['total_rows']} "
          f"平均={stats['avg_us']:.2f}us 最小={stats['min_us']:.2f} 最大={stats['max_us']:.2f}")

    # 起 HTTP 服务并请求三个接口
    httpd = srv.make_server(store, host="127.0.0.1", port=0)  # 端口 0 = 系统分配
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        health = get(f"http://127.0.0.1:{port}/health")
        assert health["status"] == "ok"
        bm = get(f"http://127.0.0.1:{port}/benchmarks?limit=3")
        assert len(bm["benchmarks"]) == 3
        st = get(f"http://127.0.0.1:{port}/stats")
        assert st["batches"] == 5
        nf = get(f"http://127.0.0.1:{port}/nope") if False else None
        print(f"\nHTTP 接口（端口 {port}）：")
        print(f"  GET /health            -> {health}")
        print(f"  GET /benchmarks?limit=3 -> 返回 {len(bm['benchmarks'])} 条")
        print(f"  GET /stats             -> {st}")
    finally:
        httpd.shutdown()

    print("\n服务端闭环全部通过。数据库文件：", db)


if __name__ == "__main__":
    main()
