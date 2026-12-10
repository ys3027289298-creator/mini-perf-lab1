# -*- coding: utf-8 -*-
"""排序服务端闭环测试：跑批 -> 落 sort_batch 基准表 -> HTTP 接口读出
-> 前端页面可取 -> POST 触发排序 -> 四点规模扫描落 sort_scale_bench。

直接运行：python3 -I tests/test_server_sort.py（需先 make 构建 libperf1.so）。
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

import sort_lab as sl  # noqa: E402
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
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(body)
        except ValueError:
            return e.code, {"raw": body}


def main():
    tmp = tempfile.mkdtemp(prefix="sort_bench_")
    db = os.path.join(tmp, "sort.db")
    store = srv.SortStore(db)
    svc = srv.SortService(store)

    # ---- 1) 服务层跑 4 批：经典/有序/随机/显式小数据，全部对拍 sorted ----
    plan = [
        (sl.gen_data(2000, "canonical"), "canonical"),
        (sl.gen_data(2000, "sorted"), "sorted"),
        (sl.gen_data(5000, "rand32"), "rand32"),
        ([3, 1, 2, 2, 0, -9, 7], "data"),
    ]
    total_rows = 0
    for i, (seq, kind) in enumerate(plan, 1):
        out = svc.run_batch(seq, kind=kind)
        check(out["result"] == sorted(seq), "第 %d 批（%s）结果与升序一致" % (i, kind))
        check(out["n"] == len(seq) and out["path"] == "list" and out["engine"],
              "第 %d 批元数据 n/path/engine 齐全" % i)
        check(out["elapsed_us"] >= 0 and out["total_us"] >= out["elapsed_us"],
              "第 %d 批分段计时合理 elapsed=%.3f total=%.3f us"
              % (i, out["elapsed_us"], out["total_us"]))
        total_rows += len(seq)
        print("  批 %d: kind=%-10s n=%6d sort=%9.3f us 封送 in/out=%6.2f/%6.2f row=%d"
              % (i, kind, out["n"], out["elapsed_us"],
                 out["marshal_in_us"], out["marshal_out_us"], out["id"]))

    # 第 5 批：零拷贝 buffer 主路径（10 万条）
    import array
    big = array.array("i", sl.gen_data(100000, "canonical"))
    out5 = svc.run_buffer_batch(big, kind="buffer")
    check(list(big) == sorted(sl.gen_data(100000, "canonical")),
          "第 5 批 buffer 零拷贝路径 10 万结果正确")
    check(out5["path"] == "buffer" and out5["marshal_in_us"] == 0.0,
          "buffer 路径封送计时记 0")
    total_rows += 100000
    print("  批 5: buffer n=100000 sort=%.3f us row=%d" % (out5["elapsed_us"], out5["id"]))

    rows = store.recent_batches(10)
    check(len(rows) == 5, "sort_batch 应有 5 行，实际 %d" % len(rows))
    check(rows[0]["batch_no"] == 5, "recent 按 id 倒序，首行 batch_no=5")
    st = store.stats()
    check(st["batches"] == 5 and int(st["total_rows"]) == total_rows,
          "聚合批数/累计条数错误：%s（期望 %d）" % (st, total_rows))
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
        code, bm3 = get(base + "/api/benchmarks")
        check(code == 200 and "benchmarks" in bm3 and len(bm3["benchmarks"]) == 5,
              "/api/benchmarks 兼容别名")
        code, stj = get(base + "/api/stats")
        check(code == 200 and stj["batches"] == 5 and int(stj["total_rows"]) == total_rows,
              "/api/stats 聚合正确")

        with urllib.request.urlopen(base + "/", timeout=10) as r:
            html = r.read().decode("utf-8")
        check(r.status == 200 and "排序批处理基准" in html and "/api/batches" in html
              and "/api/scale" in html, "GET / 返回排序仪表盘页面（含接口引用）")

        try:
            get(base + "/nope")
            check(False, "未知路径应 404")
        except urllib.error.HTTPError as e:
            check(e.code == 404, "未知路径返回 404（实际 %d）" % e.code)

        # ---- 3) POST 触发演示批（经典 2000）----
        code, resp = post(base + "/api/sort", {"n": 2000, "kind": "canonical"})
        check(code == 201, "POST /api/sort 返回 201（实际 %d %s）" % (code, resp))
        # canonical 序列是 0..999 两个排列周期，升序后前 10 个为成对的 0..4
        expect_head = [v // 2 for v in range(10)]
        check(resp.get("first10") == expect_head,
              "POST 演示批升序前 10 预览错误：%s" % resp.get("first10"))
        check(resp.get("last10") == [995, 995, 996, 996, 997, 997, 998, 998, 999, 999],
              "POST 演示批升序后 10 预览错误：%s" % resp.get("last10"))
        check(resp.get("n") == 2000 and resp.get("elapsed_us", 0) > 0
              and resp.get("marshal_in_us", 0) >= 0,
              "POST 响应含 n/排序耗时/封送分段")
        code, bm4 = get(base + "/api/batches?limit=1")
        check(bm4["batches"][0]["batch_no"] == 6 and bm4["batches"][0]["n"] == 2000,
              "POST 批次已落库并可经接口读出")

        # ---- 4) POST 显式数据 + full 结果 ----
        code, resp2 = post(base + "/api/sort",
                           {"data": [3, 1, 2, 2, 0, -4], "full": True})
        check(code == 201 and resp2.get("result") == [-4, 0, 1, 2, 2, 3],
              "POST 显式数据 full=true 返回完整升序结果：%s" % resp2.get("result"))
        code, resp3 = post(base + "/sort", {"data": [9, 8, 7]})
        check(code == 201 and resp3.get("first10") == [7, 8, 9],
              "/sort 别名可用且预览正确")

        # ---- 5) 错误分支 ----
        code, err = post(base + "/api/sort", {"n": -3})
        # n 被 clamp 到 1，所以合法；改用非法 kind
        code, err = post(base + "/api/sort", {"n": 10, "kind": "bogus"})
        check(code == 400 and "error" in err, "未知分布返回 400（实际 %d）" % code)
        code, err = post(base + "/api/sort", raw=b"{not json")
        check(code == 400, "非法 JSON 返回 400（实际 %d）" % code)
        code, err = post(base + "/api/sort", {"data": ["a", "b"]})
        check(code == 400, "非整数 data 返回 400（实际 %d）" % code)
        code, err = post(base + "/api/sort", {"data": [1, True, 2]})
        check(code == 400, "布尔混入 data 返回 400（实际 %d）" % code)

        # ---- 6) 四点扫描（测试只跑小两档验证链路，硬指标由 accept 把关）----
        code, sw = post(base + "/api/scale-sweep",
                        {"sizes": [2000, 20000], "kind": "canonical"})
        check(code == 201 and len(sw.get("scale", [])) == 2,
              "scale-sweep 返回两档（实际 %d）" % len(sw.get("scale", [])))
        row2k = [r for r in sw["scale"] if r["n"] == 2000][0]
        check(row2k["med_us"] > 0 and row2k["ns_per_elem"] > 0
              and row2k["budget_us"] == 30.0 and row2k["passed"] is True,
              "接口扫描 n=2000 计时 %.3f us 且按 30us 预算判定通过" % row2k["med_us"])
        code, scale = get(base + "/api/scale")
        check(code == 200 and len(scale["scale"]) >= 2, "/api/scale 读出规模基准行")
    finally:
        httpd.shutdown()
        httpd.server_close()

    print("\ntest_server_sort fails=%d；临时数据库：%s" % (fails, db))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
