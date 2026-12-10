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
    tmp = tempfile.mkdtemp(prefix="mergebench_")
    db = os.path.join(tmp, "bench.db")
    store = srv.BenchmarkStore(db)
    svc = srv.MergeService(store, workers=1)

    sizes = [(1000, 1000), (1, 1), (0, 0), (2000, 500), (20000, 20000), (5, 0)]
    for i, (na, nb) in enumerate(sizes, 1):
        a = sorted(rng.randrange(-1000, 1000) for _ in range(na))
        b = sorted(rng.randrange(-1000, 1000) for _ in range(nb))
        out = svc.run_batch(a, b)
        assert out["result"] == sorted(a + b), "第 %d 批结果错误" % i
        assert out["n"] == na + nb
        print("批 %d: n_a=%6d n_b=%6d 合计=%6d 合并=%8.2f us  封送入=%7.2f 出=%7.2f  row=%d"
              % (i, na, nb, out["n"], out["elapsed_us"],
                 out["marshal_in_us"], out["marshal_out_us"], out["id"]))

    rows = store.recent(10)
    assert len(rows) == len(sizes), "基准表应有 %d 行，实际 %d" % (len(sizes), len(rows))
    assert rows[0]["batch_no"] == len(sizes), "recent 应按 id 倒序"
    assert all(r["n"] == r["n_a"] + r["n_b"] for r in rows), "n 应等于两段之和"
    print("\n基准表最近记录（倒序）：")
    for r in rows:
        print("  id=%d batch=%d n_a=%d n_b=%d n=%d %.2f us"
              % (r["id"], r["batch_no"], r["n_a"], r["n_b"], r["n"], r["elapsed_us"]))

    stats = store.stats()
    assert stats["batches"] == len(sizes)
    assert stats["total_rows"] == sum(a + b for a, b in sizes)
    print("\n聚合：批数=%d 总行数=%d 平均=%.2fus 最小=%.2f 最大=%.2f"
          % (stats["batches"], stats["total_rows"], stats["avg_us"],
             stats["min_us"], stats["max_us"]))

    # 空批也落库：两段都空时 n=0，接口照样看得到
    check = [r for r in rows if r["n"] == 0]
    assert check, "两段都空的那批应也在表里"
    print("两段都空的一批已落库：id=%d n=%d" % (check[0]["id"], check[0]["n"]))

    httpd = srv.make_server(store, host="127.0.0.1", port=0)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        health = get("http://127.0.0.1:%d/health" % port)
        assert health["status"] == "ok"
        bm = get("http://127.0.0.1:%d/batches?limit=3" % port)
        assert len(bm["batches"]) == 3
        assert all("n" in b and "n_a" in b and "n_b" in b for b in bm["batches"])
        st = get("http://127.0.0.1:%d/stats" % port)
        assert st["batches"] == len(sizes)
        print("\nHTTP 接口（端口 %d）：" % port)
        print("  GET /health             -> %s" % health)
        print("  GET /batches?limit=3    -> 返回 %d 条，首条 n=%d"
              % (len(bm["batches"]), bm["batches"][0]["n"]))
        print("  GET /stats              -> %s" % st)
        page = urllib.request.urlopen("http://127.0.0.1:%d/" % port, timeout=5).read()
        assert b"\u5e76\u5165" in page or len(page) > 100
        print("  GET /                   -> 前端页面 %d 字节" % len(page))
    finally:
        httpd.shutdown()

    print("\n服务端闭环全部通过。数据库文件：", db)
    return 0


if __name__ == "__main__":
    sys.exit(main())
