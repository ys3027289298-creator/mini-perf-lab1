# -*- coding: utf-8 -*-
"""服务端链路集成测试：HTTP + SQLite 统计表 + 前缀引擎 + 前端页面。

直接运行：python3 -I tests/test_rs_server.py
用端口 0 起真实 ThreadingHTTPServer（线程内），临时 SQLite 文件，
不依赖外部进程/第三方包。退出码非 0 即失败。
"""
import json
import os
import sqlite3
import sys
import tempfile
import threading
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
sys.path.insert(0, os.path.join(ROOT, "python"))

import rs_service  # noqa: E402

FAILS = []
CHECKS = 0


def check(name, cond, detail=""):
    global CHECKS
    CHECKS += 1
    print(("  PASS " if cond else "  FAIL ") + name + (("  -- " + detail) if detail else ""))
    if not cond:
        FAILS.append(name)


class Client:
    def __init__(self, port):
        self.base = "http://127.0.0.1:%d" % port

    def call(self, method, path, obj=None, raw=False):
        data = None
        headers = {}
        if obj is not None:
            data = json.dumps(obj).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read()
                status = r.status
        except urllib.error.HTTPError as e:
            body = e.read()
            status = e.code
        if raw:
            return status, body
        try:
            return status, json.loads(body.decode("utf-8"))
        except Exception:
            return status, body


def lcg_intervals(n, k, seed):
    s = seed & 0xffffffff
    out = []
    for _ in range(k):
        s = (s * 1103515245 + 12345) & 0xffffffff
        lo = s % (n + 1)
        s = (s * 1103515245 + 12345) & 0xffffffff
        hi = s % (n + 1)
        if lo > hi:
            lo, hi = hi, lo
        if lo == hi:
            hi = lo + 1 if lo < n else lo
        if hi > n:
            hi = n
        out.append((lo, hi))
    return out


def main():
    tmp = tempfile.mkdtemp(prefix="rs-srv-test-")
    db_path = os.path.join(tmp, "rs_test.db")
    httpd, service = rs_service.build_server(db_path, "127.0.0.1", 0)
    port = httpd.server_address[1]
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    c = Client(port)
    print("== test_rs_server：真实 HTTP 服务，端口 %d，db=%s ==" % (port, db_path))
    try:
        # 1) health
        st, h = c.call("GET", "/api/health")
        check("health 200 且引擎为 p1_rs", st == 200 and h.get("ok") and "p1_rs" in h.get("impl", ""),
              str(h)[:160])
        check("内置 demo-2000 已驻留", h.get("datasets_resident", 0) >= 1)

        # 2) 前端页面
        st, html = c.call("GET", "/", raw=True)
        page = html.decode("utf-8", "replace")
        check("GET / 返回前端页面且含题面关键词",
              st == 200 and "区间和统计" in page and "rs_batch" in page and "p1_rs" in page,
              "bytes=%d" % len(html))

        # 3) 数据集列表含 demo
        st, d = c.call("GET", "/api/datasets")
        ids = {x["id"]: x for x in d.get("datasets", [])}
        check("数据集列表含 demo-2000 n=2000 resident",
              st == 200 and "demo-2000" in ids and ids["demo-2000"]["n"] == 2000
              and ids["demo-2000"]["resident"], str(list(ids)))

        # 4) 注册自定义小数据集
        st, d = c.call("POST", "/api/datasets",
                        {"id": "t1", "name": "固定向量", "values": [1, -2, 3, -4, 5, 6]})
        check("注册自定义数据集 t1 n=6 heap=72",
              st == 201 and d.get("id") == "t1" and d.get("n") == 6 and d.get("heap_bytes") == 72,
              str(d))

        # 5) 批次：已知和 + 空区间
        st, b = c.call("POST", "/api/datasets/t1/batches",
                       {"intervals": [[0, 6], [1, 4], [2, 2], [6, 6], [3, 4]]})
        check("固定向量批次和正确（含两个空区间）",
              st == 200 and b.get("sums") == [9, -3, 0, 0, -4], str(b.get("sums")))
        check("每批恰好 1 次 batch FFI", b.get("ffi_calls_this_batch") == 1,
              str(b.get("ffi_calls_this_batch")))
        bid_small = b.get("batch_id")

        # 6) 非法请求 -> 400/404
        for bad, label in [
            ({"intervals": [[0, 100]]}, "hi 越界"),
            ({"intervals": [[5, 2]]}, "lo>hi"),
            ({"intervals": [[-1, 3]]}, "负端点"),
            ({"intervals": "nope"}, "intervals 非数组"),
            ({"intervals": []}, "空批次"),
        ]:
            st, _ = c.call("POST", "/api/datasets/t1/batches", bad)
            check("非法批次被拒：%s -> 400" % label, st == 400, "status=%s" % st)
        st, _ = c.call("POST", "/api/datasets/nope/batches", {"intervals": [[0, 1]]})
        check("未知数据集 -> 404", st == 404, "status=%s" % st)
        st, d2 = c.call("POST", "/api/datasets", {"values": [1, 2, 2 ** 31]})
        check("超出 int32 的值 -> 400", st == 400, "status=%s %s" % (st, str(d2)[:80]))

        # 7) 一万区间压测批（demo-2000），全量对拍 + 落库
        st, b = c.call("POST", "/api/datasets/demo-2000/stress", {"k": 10000, "seed": 7})
        check("stress 10000 批 200", st == 200 and b.get("k") == 10000, str(b)[:120])
        check("stress 每批 1 次 FFI", b.get("ffi_calls_this_batch") == 1,
              str(b.get("ffi_calls_this_batch")))
        intervals = [tuple(x) for x in b["intervals"]]
        sums = b["sums"]
        data = rs_service.demo_values()
        ref = [sum(data[l:r]) for l, r in intervals]
        check("stress 一万区间与 Python 逐项相加完全一致", sums == ref,
              "mismatch=%d" % sum(1 for x, y in zip(sums, ref) if x != y))
        bid_big = b.get("batch_id")

        # 8) 数据库统计表确实落了批次与明细
        db = sqlite3.connect(db_path)
        try:
            row = db.execute("SELECT k, ffi_calls FROM rs_batch WHERE batch_id=?",
                             (bid_big,)).fetchone()
            check("rs_batch 有压测批次记录 k=10000 ffi=1", row == (10000, 1), str(row))
            n_items = db.execute("SELECT COUNT(*) FROM rs_item WHERE batch_id=?",
                                 (bid_big,)).fetchone()[0]
            check("rs_item 落了 10000 行明细", n_items == 10000, str(n_items))
            sample = db.execute("SELECT lo,hi,sum FROM rs_item WHERE batch_id=? AND idx=?",
                                (bid_big, 0)).fetchone()
            check("rs_item 首行与接口/参考一致",
                  sample == (intervals[0][0], intervals[0][1], ref[0]), str(sample))
            n_ds = db.execute("SELECT COUNT(*) FROM rs_dataset").fetchone()[0]
            check("rs_dataset 至少有 demo+t1 两行", n_ds >= 2, str(n_ds))
        finally:
            db.close()

        # 9) 历史接口与明细接口（前端取数路径）
        st, hb = c.call("GET", "/api/batches?dataset_id=demo-2000&limit=50")
        bids = [x["batch_id"] for x in hb.get("batches", [])]
        check("GET /api/batches 含压测批", st == 200 and bid_big in bids, str(bids[:5]))
        st, detail = c.call("GET", "/api/batches/" + bid_big)
        check("GET /api/batches/<id> 返回 10000 条明细",
              st == 200 and detail.get("k") == 10000 and len(detail.get("items", [])) == 10000,
              "k=%s items=%d" % (detail.get("k"), len(detail.get("items", []))))
        st, detail_small = c.call("GET", "/api/batches/" + bid_small)
        check("小批次明细和正确", st == 200 and [i["sum"] for i in detail_small["items"]]
              == [9, -3, 0, 0, -4])
        st, _ = c.call("GET", "/api/batches/no-such-bid")
        check("不存在批次 -> 404", st == 404, "status=%s" % st)

        # 10) 封送总账：建表 FFI 次数与批次 FFI 次数随请求增长但每批恒定 1。
        #     合法批次共 2 次（t1 小批 + demo 万区间压测）；5 个非法请求
        #     在参数校验阶段被拒，不进入 C，故不增加 batch 计数。
        st, h2 = c.call("GET", "/api/health")
        fc = h2.get("ffi_calls", {})
        check("健康接口暴露 FFI 计数且 build=2（demo+t1）、batch=2",
              fc.get("p1_rs_build") == 2 and fc.get("p1_rs_batch") == 2, str(fc))

    finally:
        httpd.shutdown()
        th.join(timeout=10)
        httpd.server_close()
        service.close()

    print("=" * 78)
    if FAILS:
        print("test_rs_server.py FAIL: %d 项失败（共 %d 检查）" % (len(FAILS), CHECKS))
        for f in FAILS:
            print("  - " + f)
        return 1
    print("test_rs_server.py ALL PASS：%d 项检查全部通过（HTTP+SQLite+前端+对拍）" % CHECKS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
