# -*- coding: utf-8 -*-
"""服务端闭环测试：查询 -> 落点落 sqlite 基准表 -> HTTP 接口/前端页可读。

直接运行：python3 -I tests/test_lb_server.py
"""
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import lb_server as srv  # noqa: E402


def request(url, payload=None, method=None):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            body = r.read().decode("utf-8")
            return r.status, (json.loads(body) if body.startswith("{") or body.startswith("[") else body)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8")
        try:
            return e.code, json.loads(body)
        except ValueError:
            return e.code, body


def main():
    tmp = tempfile.mkdtemp(prefix="lbdb_")
    db = os.path.join(tmp, "lb_query.db")
    store = srv.QueryStore(db)
    table = list(range(100))  # 简单严格表，断言直观
    svc = srv.LBQueryService(store, table=table, table_name="range_0_99")

    # 单次查询与边界
    r = svc.query(50)
    assert r["position"] == 50 and r["n"] == 100 and r["id"] is not None, r
    r_end = svc.query(1000)
    assert r_end["position"] == 100 and r_end["at_end"], r_end
    r_low = svc.query(-1)
    assert r_low["position"] == 0 and not r_low["at_end"], r_low
    print("  单查：key=50 -> %d；key=1000 -> %d(末尾)；key=-1 -> %d"
          % (r["position"], r_end["position"], r_low["position"]))

    # 整批（两次封送）并逐条落库
    batch = svc.query_batch([0, 10, 99, 100, -5])
    assert batch["results"] == [
        {"key": 0, "position": 0, "at_end": False},
        {"key": 10, "position": 10, "at_end": False},
        {"key": 99, "position": 99, "at_end": False},
        {"key": 100, "position": 100, "at_end": True},
        {"key": -5, "position": 0, "at_end": False},
    ], batch["results"]
    assert batch["rows_logged"] == 5
    print("  整批 5 key：%s，摊薄 %.2f ns/query，落库 %d 行"
          % ([x["position"] for x in batch["results"]],
             batch["ns_per_query"], batch["rows_logged"]))

    rows = store.recent(100)
    assert len(rows) == 8, "基准表应有 8 行，实际 %d" % len(rows)
    stats = store.stats()
    assert stats["queries"] == 8 and stats["table_n"] == 100
    assert stats["at_end"] == 2, "应有 2 次落在末尾（单查 1000 + 批 key=100）"
    assert len(stats["position_hist"]) == 10 and sum(stats["position_hist"]) == 8
    print("  基准表 8 行；stats：at_end=%d，直方图=%s"
          % (stats["at_end"], stats["position_hist"]))

    # HTTP 闭环
    httpd = srv.make_server(store, svc, host="127.0.0.1", port=0)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    base = "http://127.0.0.1:%d" % port
    try:
        code, health = request(base + "/health")
        assert code == 200 and health["status"] == "ok" and health["table_n"] == 100, health
        print("  GET /health ->", health)

        code, table_api = request(base + "/api/table")
        assert code == 200 and table_api["values"] == list(range(100)), "table 接口内容错误"
        print("  GET /api/table -> n=%d" % table_api["n"])

        code, page = request(base + "/")
        assert code == 200 and isinstance(page, str) and "每次查到哪" in page, "前端页缺失"
        print("  GET / -> 前端页面 %d 字节，含标题 ✓" % len(page))

        code, q = request(base + "/api/queries?limit=3")
        assert code == 200 and len(q["queries"]) == 3
        assert q["queries"][0]["key"] == -5, "recent 应按 id 倒序"
        print("  GET /api/queries?limit=3 -> 最近 key=%s"
              % [r["key"] for r in q["queries"]])

        code, st = request(base + "/api/stats")
        assert code == 200 and st["queries"] == 8
        print("  GET /api/stats -> queries=%d at_end=%d" % (st["queries"], st["at_end"]))

        code, resp = request(base + "/api/query", {"key": 42})
        assert code == 200 and resp["position"] == 42 and resp["id"] is not None, resp
        print("  POST /api/query {key:42} -> position=%d，落库 id=%d"
              % (resp["position"], resp["id"]))

        code, q2 = request(base + "/api/queries?limit=1")
        assert code == 200 and q2["queries"][0]["key"] == 42, "新查询应出现在最近记录"

        code, b = request(base + "/api/batch", {"keys": [1, 2, 3]})
        assert code == 200 and [r["position"] for r in b["results"]] == [1, 2, 3]
        assert b["rows_logged"] == 3
        print("  POST /api/batch [1,2,3] -> %s，batch_no=%d"
              % ([r["position"] for r in b["results"]], b["batch_no"]))

        # 错误处理
        code, err = request(base + "/api/query", {"key": "not-an-int"})
        assert code == 400 and "error" in err, (code, err)
        code, err = request(base + "/api/query", {"key": 10 ** 18})
        assert code == 400, (code, err)
        code, err = request(base + "/api/batch", {"keys": []})
        assert code == 400, (code, err)
        code, err = request(base + "/nope")
        assert code == 404, (code, err)
        print("  异常输入/未知路由 -> 400/400/400/404 ✓")

        code, st2 = request(base + "/api/stats")
        assert st2["queries"] == 8 + 1 + 3, st2
        print("  最终聚合 queries=%d（8 种子 + 1 单查 + 3 批查）" % st2["queries"])
    finally:
        httpd.shutdown()
        svc.close()

    print("\ntest_lb_server 全部通过。数据库：", db)


if __name__ == "__main__":
    main()
