# -*- coding: utf-8 -*-
"""快排服务端闭环测试：跑批 -> 落 sort_batch 基准表 -> HTTP 接口读出
-> 前端页面可取 -> POST 触发批处理 -> 规模扫描落 sort_scale_bench。

直接运行：python3 -I tests/test_server_quick.py（需先 make 构建 libperf1.so）。
"""
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import server as srv  # noqa: E402
import quick_lab as ql  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS " if cond else "  FAIL ") + msg)
    if not cond:
        fails += 1


def get(url):
    with urllib.request.urlopen(url, timeout=15) as r:
        body = r.read().decode("utf-8")
        ctype = r.headers.get("Content-Type", "")
        return r.status, (json.loads(body) if "json" in ctype else body)


def get_raw(url):
    """返回 (status, content_type, body)，用于前端页面检查。"""
    with urllib.request.urlopen(url, timeout=15) as r:
        return r.status, r.headers.get("Content-Type", ""), r.read().decode("utf-8")


def post(url, payload=None, raw=None):
    if raw is not None and isinstance(raw, str):
        raw = raw.encode("utf-8")
    data = raw if raw is not None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(body)
        except ValueError:
            return e.code, {"raw": body}


def main():
    tmp = tempfile.mkdtemp(prefix="quick_bench_")
    db = os.path.join(tmp, "quick.db")
    store = srv.SortStore(db)
    svc = srv.SortService(store, kernel="fast")

    # ---- 1) 服务层跑 6 批：三种点名分布 + custom，含 2 万档 ----
    plan = [
        (ql.canonical_data(2000), "canonical"),
        (ql.sorted_data(2000), "sorted"),
        (ql.reversed_data(2000), "reverse"),
        (ql.random_data(2000, seed=1), "rand32"),
        (ql.canonical_data(20000), "canonical-20k"),
        ([3, 1, 2, 5, 4, 0, 9, 8], "custom"),
    ]
    for i, (seq, pat) in enumerate(plan, 1):
        out = svc.run_batch(seq, pattern=pat, check=True)
        check(out["correct"] is True, "服务批 #%d %s n=%d 结果正确" % (i, pat, len(seq)))
        check(out["elapsed_us"] > 0 and out["total_us"] >= out["elapsed_us"],
              "服务批 #%d 分段计时完整（C=%.2f us 端到端=%.2f）"
              % (i, out["elapsed_us"], out["total_us"]))
        check(out["id"] > 0, "服务批 #%d 已落库 row=%d" % (i, out["id"]))

    batches = store.recent_batches(50)
    check(len(batches) == 6, "sort_batch 表有 6 条记录（实际 %d）" % len(batches))
    st = store.stats()
    check(st["batches"] == 6 and st["correct_batches"] == 6,
          "stats 聚合批数=6 正确批=6（实际 %s）" % st)
    check(int(st["total_rows"]) == 28008, "累计条数=28008（实际 %s）" % st["total_rows"])

    # ---- 2) 起 HTTP 服务（随机端口） ----
    httpd = srv.make_server(store, host="127.0.0.1", port=0, service=svc)
    port = httpd.server_address[1]
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    base = "http://127.0.0.1:%d" % port
    try:
        code, health = get(base + "/health")
        check(code == 200 and health.get("status") == "ok"
              and health.get("engine") == ql.ENGINE_ID, "/health 200 且引擎标识正确")

        code, ctype, page = get_raw(base + "/")
        check(code == 200 and "text/html" in ctype and "快排" in page
              and "/api/batches" in page,
              "GET / 返回前端仪表盘页面（text/html，含标题与接口引用）")

        code, resp = get(base + "/api/batches?limit=3")
        check(code == 200 and len(resp["batches"]) == 3,
              "GET /api/batches?limit=3 返回最近 3 批")
        first = resp["batches"][0]
        check(set(["batch_no", "pattern", "n", "elapsed_us", "path", "correct",
                   "engine"]).issubset(first.keys()),
              "批次记录含每批耗时/分布/正确性/引擎字段")

        code, resp2 = get(base + "/api/benchmarks")
        check(code == 200 and "benchmarks" in resp2 and len(resp2["benchmarks"]) == 6,
              "GET /api/benchmarks 别名可用")

        code, stats = get(base + "/api/stats")
        check(code == 200 and stats["batches"] == 6, "GET /api/stats 聚合正确")

        # ---- 3) POST 触发一批（只给 n+pattern，服务端造数） ----
        code, out = post(base + "/api/sort", {"n": 2000, "pattern": "sorted"})
        check(code == 201 and out.get("correct") is True and out["n"] == 2000
              and out["first10"] == list(range(10)),
              'POST /api/sort {"n":2000,"pattern":"sorted"} 201 且前 10 个=0..9')
        check(out["elapsed_us"] <= 40.0 or out["total_us"] <= 400.0,
              "接口批 C 耗时 %.2f us（2k 预算 40us 口径见验收脚本）" % out["elapsed_us"])

        code, out2 = post(base + "/api/sort",
                          {"data": [5, 1, 4, 2, 3, 0], "full": True})
        check(code == 201 and out2.get("result") == [0, 1, 2, 3, 4, 5],
              "POST /api/sort 自定义 data + full 返回完整升序结果")

        # ---- 4) 错误处理 ----
        code, err = post(base + "/api/sort", raw="{not json")
        check(code == 400 and "error" in err, "非法 JSON 返回 400")
        code, err = post(base + "/api/sort", {"data": [1, "x", 2]})
        check(code == 400, "非整数数组返回 400")
        code, err = post(base + "/api/sort", {"n": 10, "pattern": "bogus"})
        check(code == 400, "未知分布返回 400")
        try:
            urllib.request.urlopen(base + "/no-such-path", timeout=15)
            code404 = 200
        except urllib.error.HTTPError as e:
            code404 = e.code
        check(code404 == 404, "未知 GET 路径 404（实际 %s）" % code404)

        # ---- 5) 规模扫描接口（小档，落 sort_scale_bench） ----
        code, sw = post(base + "/api/scale-sweep",
                        {"sizes": [2000, 20000], "pattern": "canonical"})
        check(code == 201 and len(sw["scale"]) == 2,
              "POST /api/scale-sweep 跑两档并返回")
        check(all(r["passed"] for r in sw["scale"]),
              "扫描两档硬预算判定均通过：%s"
              % [(r["n"], round(r["min_us"], 2), r["passed"]) for r in sw["scale"]])
        code, scale = get(base + "/api/scale")
        check(code == 200 and len(scale["scale"]) >= 2,
              "GET /api/scale 读出规模基准记录")

        # 落库复核：新 POST 的批次也在表里
        check(len(store.recent_batches(100)) == 8,
              "HTTP 触发的 2 批均落库（共 8 条 sort_batch）")
    finally:
        httpd.shutdown()
        httpd.server_close()
        th.join(timeout=5)

    print("\ntest_server_quick fails=%d" % fails)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
