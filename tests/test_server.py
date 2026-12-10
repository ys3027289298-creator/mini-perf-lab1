# -*- coding: utf-8 -*-
"""服务闭环测试：拿数 -> 批处理分割 -> 计时落基准表 -> 接口/前端读到每批耗时。

直接运行：
    python3 -I tests/test_server.py
"""
import array
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import server as srv

fails = 0


def check(name, cond, detail=""):
    global fails
    if not cond:
        fails += 1
        print(f"FAIL {name}: {detail}")
    else:
        print(f"ok   {name}" + (f"  ({detail})" if detail else ""))


def get(url):
    # 显式绕过环境里的 HTTP(S)_PROXY：被测服务就在本机回环上
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=10) as r:
        return r.status, r.read()


def main():
    db = os.path.join(tempfile.mkdtemp(prefix="splitbench-"), "bench.db")
    store = srv.BenchmarkStore(db)
    svc = srv.SplitService(store)

    # 1) 批处理路径：list 进 -> 两半出 -> 落库
    data = [(i * 37) % 1000 for i in range(2000)]
    out = svc.run_batch(data, 500)
    check("run_batch 结果两半", all(v < 500 for v in out["less"])
          and all(v >= 500 for v in out["ge"]))
    check("run_batch 计数", out["nless"] == 1000, str(out["nless"]))
    check("run_batch 返回表行 id", isinstance(out["id"], int) and out["id"] > 0)

    # 2) 零拷贝主路径
    buf = array.array("i", data)
    out2 = svc.run_buffer_batch(buf, 500)
    check("run_buffer_batch 原地", all(v < 500 for v in buf[:out2["nless"]])
          and all(v >= 500 for v in buf[out2["nless"]:]))
    check("run_buffer_batch 免封送计时",
          out2["marshal_in_us"] == 0.0 and out2["marshal_out_us"] == 0.0
          and out2["elapsed_us"] < 50.0,
          f"marshal_in={out2['marshal_in_us']} out={out2['marshal_out_us']} "
          f"elapsed={out2['elapsed_us']:.2f}µs")

    # 2b) bytes 批处理路径：服务端真实形态，恰好两次批量字节搬运
    raw = array.array("i", data).tobytes()
    svc.splitter.reset_marshal_count()
    out3 = svc.run_bytes_batch(raw, 500)
    lo_b, ge_b = out3["less"], out3["ge"]
    lv = array.array("i"); lv.frombytes(lo_b)
    gv = array.array("i"); gv.frombytes(ge_b)
    check("run_bytes_batch 分对", all(v < 500 for v in lv) and all(v >= 500 for v in gv)
          and out3["nless"] == 1000, f"nless={out3['nless']}")
    check("run_bytes_batch 两次封送", svc.splitter.marshal_count == 2,
          str(svc.splitter.marshal_count))

    # 3) 基准表里能查到每批耗时
    rows = store.recent(10)
    check("基准表有记录", len(rows) == 3, f"{len(rows)} 行")
    r = rows[0]
    for col in ("batch_no", "n", "pivot", "elapsed_us", "nless", "created_at"):
        check(f"基准表字段 {col}", col in r and r[col] is not None, str(r.get(col)))
    st = store.stats()
    check("聚合统计", st["batches"] == 3 and st["total_rows"] == 6000, str(st))

    # 4) HTTP 接口：前端按接口看每批分了多久
    httpd = srv.make_server(store, host="127.0.0.1", port=0)
    port = httpd.server_address[1]
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{port}"
    try:
        code, body = get(base + "/health")
        check("GET /health", code == 200 and json.loads(body)["status"] == "ok")

        code, body = get(base + "/benchmarks?limit=10")
        payload = json.loads(body)
        check("GET /benchmarks", code == 200 and len(payload["benchmarks"]) == 3)
        check("接口带版本号", payload["version"] == rows[0]["id"], str(payload.get("version")))
        check("接口含分割耗时", "elapsed_us" in payload["benchmarks"][0])

        code, body = get(base + "/stats")
        check("GET /stats", code == 200 and json.loads(body)["batches"] == 3)

        code, html = get(base + "/")
        check("GET / 前端页", code == 200 and b"<table" in html and b"/benchmarks" in html)

        # 5) 新批次落库后，接口与缓存都更新
        svc.run_batch([1, 2, 3] * 10, 2)
        _, body2 = get(base + "/benchmarks?limit=10")
        p2 = json.loads(body2)
        check("新批次可见", len(p2["benchmarks"]) == 4 and p2["version"] > payload["version"],
              f"{payload['version']} -> {p2['version']}")

        # 6) limit 参数生效并被限幅
        _, b3 = get(base + "/benchmarks?limit=1")
        check("limit 生效", len(json.loads(b3)["benchmarks"]) == 1)
        _, b4 = get(base + "/benchmarks?limit=99999")
        check("limit 限幅", len(json.loads(b4)["benchmarks"]) == 4)

        try:
            get(base + "/nope")
            check("未知路径 404", False, "应当抛 HTTPError")
        except urllib.error.HTTPError as e:
            check("未知路径 404", e.code == 404, f"status={e.code}")
    finally:
        httpd.shutdown()
        httpd.server_close()

    print()
    if fails:
        print(f"fails={fails}")
        return 1
    print("fails=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
