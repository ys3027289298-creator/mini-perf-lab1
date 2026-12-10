# -*- coding: utf-8 -*-
"""旋转服务端闭环测试：跑批 -> 落 rotate_batch 基准表 -> HTTP 接口读出
-> 前端页面可取 -> POST 触发批处理 -> 规模扫描落 rotate_scale_bench。

直接运行：python3 -I tests/test_server_rotate.py（需先 make 构建 libperf1.so）。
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

import server as srv  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS " if cond else "  FAIL ") + msg)
    if not cond:
        fails += 1


def get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def post(url, payload=None, raw=None):
    data = raw if raw is not None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(body)
        except ValueError:
            return e.code, {"raw": body}


def main():
    tmp = tempfile.mkdtemp(prefix="rotate_bench_")
    db = os.path.join(tmp, "rotate.db")
    store = srv.RotateStore(db)
    svc = srv.RotateService(store, algo="fast")

    # ---- 1) 服务层跑 5 批，含 k=0 与 10 万条整圈 ----
    plan = [(2000, 5), (2000, 0), (5000, 7), (20000, 5)]
    for i, (n, k) in enumerate(plan, 1):
        data = srv.demo_data(n, batch_hint=i)
        out = svc.run_batch(data, k)
        want = __import__("rotate_lab").expected_left(data, k)
        check(out["result"] == want, "第 %d 批 list 路径结果错误" % i)
        check(out["rotated"] == n and out["n"] == n, "第 %d 批旋转条数=%d" % (i, out["rotated"]))
        print("  批 %d: n=%6d k=%2d->%2d elapsed=%9.3f us row=%d"
              % (i, n, k, out["k_norm"], out["elapsed_us"], out["id"]))

    # 第 5 批：100k 量级整圈，走零拷贝 buffer 主路径
    import array
    big = array.array("i", srv.demo_data(100000, batch_hint=9))
    out5 = svc.run_buffer_batch(big, 100000)
    check(out5["k_norm"] == 0 and list(big) == srv.demo_data(100000, batch_hint=9),
          "100k 整圈未回到原样")
    print("  批 5: n=100000 k=100000->0（整圈）elapsed=%.3f us row=%d"
          % (out5["elapsed_us"], out5["id"]))

    rows = store.recent_batches(10)
    check(len(rows) == 5, "rotate_batch 应有 5 行，实际 %d" % len(rows))
    check(rows[0]["batch_no"] == 5, "recent 应按 id 倒序，首行 batch_no=5")
    st = store.stats()
    check(st["batches"] == 5 and int(st["total_rotated"]) == 129000,
          "聚合批数/累计旋转条数错误：%s" % st)
    print("  库内聚合：", st)

    # ---- 2) 起 HTTP 服务（端口 0 由系统分配）----
    httpd = srv.make_server(store, host="127.0.0.1", port=0, service=svc)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    base = "http://127.0.0.1:%d" % port
    try:
        code, health = get(base + "/health")
        check(code == 200 and health["status"] == "ok" and health["engine"],
              "/health -> %s" % health)

        code, bm = get(base + "/api/batches?limit=3")
        check(code == 200 and len(bm["batches"]) == 3, "/api/batches?limit=3 返回 3 条")
        code, bm2 = get(base + "/batches")
        check(code == 200 and len(bm2["batches"]) == 5, "/batches 别名返回全部 5 条")
        code, bm3 = get(base + "/benchmarks")
        check(code == 200 and "benchmarks" in bm3 and len(bm3["benchmarks"]) == 5,
              "/benchmarks 兼容别名")
        code, stj = get(base + "/api/stats")
        check(code == 200 and stj["batches"] == 5 and int(stj["total_rotated"]) == 129000,
              "/api/stats 聚合正确")

        with urllib.request.urlopen(base + "/", timeout=10) as r:
            html = r.read().decode("utf-8")
        check(r.status == 200 and "左转批处理基准" in html and "/api/batches" in html,
              "GET / 返回前端仪表盘页面")

        code, nf = get(base + "/no-such-path") if False else (None, None)
        try:
            get(base + "/nope")
            check(False, "未知路径应 404")
        except urllib.error.HTTPError as e:
            check(e.code == 404, "未知路径返回 404（实际 %d）" % e.code)

        # ---- 3) POST 触发一批（服务端生成演示数据）----
        code, resp = post(base + "/api/rotate", {"n": 2000, "k": 5})
        check(code == 201, "POST /api/rotate 返回 201（实际 %d %s）" % (code, resp))
        expect_head = [(i * 37) % 1000 for i in range(5, 15)]
        check(resp.get("first10") == expect_head,
              "POST 演示批前 10 个预览错误：%s" % resp.get("first10"))
        check(resp.get("rotated") == 2000 and resp.get("k_norm") == 5,
              "POST 响应含每批旋转条数与规范化 k")
        code, bm4 = get(base + "/api/batches?limit=1")
        check(bm4["batches"][0]["batch_no"] == 6 and bm4["batches"][0]["n"] == 2000,
              "POST 批次已落库并可经接口读出")

        # ---- 4) POST 显式数据 + k=2 ----
        code, resp2 = post(base + "/api/rotate", {"data": [1, 2, 3, 4, 5], "k": 2})
        check(code == 201 and resp2.get("first10") == [3, 4, 5, 1, 2],
              "POST 显式数据旋转预览错误：%s" % resp2.get("first10"))

        # ---- 5) 错误分支 ----
        code, err = post(base + "/api/rotate", {"n": 10, "k": -1})
        check(code == 400 and "error" in err, "k=-1 返回 400（实际 %d）" % code)
        code, err = post(base + "/api/rotate", raw=b"{not json")
        check(code == 400, "非法 JSON 返回 400（实际 %d）" % code)
        code, err = post(base + "/api/rotate", {"data": ["a", "b"], "k": 1})
        check(code == 400, "非整数 data 返回 400（实际 %d）" % code)

        # ---- 6) 规模扫描落基准表，前端 /api/scale 可读 ----
        code, sw = post(base + "/api/scale-sweep", {"sizes": [2000, 10000], "k": 5})
        check(code == 201 and len(sw.get("scale", [])) == 2, "scale-sweep 返回两档")
        row2k = [r for r in sw["scale"] if r["n"] == 2000][0]
        # 闭环测试只验证扫描链路与落库；5us 硬预算由 bench_accept_rotate 用
        # 千次中位数在独立验收里把关，避免共享机器上的单次噪声让闭环测试 flaky。
        check(row2k["med_us"] > 0 and row2k["ns_per_elem"] > 0,
              "接口扫描 n=2000 产出计时 %.3f us" % row2k["med_us"])
        code, scale = get(base + "/api/scale")
        check(code == 200 and len(scale["scale"]) >= 2, "/api/scale 读出规模基准行")
    finally:
        httpd.shutdown()
        httpd.server_close()

    print("\ntest_server_rotate fails=%d；临时数据库：%s" % (fails, db))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
