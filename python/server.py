# -*- coding: utf-8 -*-
"""旋转批处理服务：快速左转跑在服务端批处理路径上，计时落 SQLite 基准表，
前端通过 HTTP 接口按批次查看“每批转了多少条、移了几位、耗时多少”。

对应任务要求：
  * 旋转走 ``rotate_lab.RotateEngine``（C 环移内核 + ctypes 整批绑定，
    整批最多两次批量封送，内核零堆分配）；
  * 每批一条记录写入 sqlite 的 ``rotate_batch`` 基准表（标准库，无外部依赖），
    规模扫描结果写入 ``rotate_scale_bench``；
  * ``make_server`` 提供只读/触发接口与 ``bench/index.html`` 仪表盘：
      GET  /                      前端页面
      GET  /health                健康检查
      GET  /api/batches           每批记录（前端主接口，别名 /batches、/benchmarks）
      GET  /api/stats             聚合：批数、累计旋转条数、耗时分布
      GET  /api/scale             逐档规模基准记录
      POST /api/rotate            触发一批旋转并落库（别名 /api/batches、/rotate）
      POST /api/scale-sweep       跑一次逐档扫描并落规模基准表（小档）

三层可单独使用：RotateStore（表读写）/ RotateService（跑批+计时+落库）/
make_server（HTTP + 静态页）。
"""
import json
import os
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import rotate_lab

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ALGO_ID = rotate_lab.ENGINE_ID  # "rotate-cycle-gcd-v1"

_SCHEMA_BATCH = """
CREATE TABLE IF NOT EXISTS rotate_batch (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_no       INTEGER NOT NULL,          -- 服务内单调递增的批次号
    k              INTEGER NOT NULL,          -- 本批要求左转的位数（原始值）
    k_norm         INTEGER NOT NULL,          -- 按 n 取模后的实际移位位数
    n              INTEGER NOT NULL,          -- 本批输入条数
    rotated        INTEGER NOT NULL,          -- 实际旋转条数（排列保证 == n）
    elapsed_us     REAL    NOT NULL,          -- 纯 C 旋转段耗时（微秒，含 ctypes 调用）
    marshal_in_us  REAL,                      -- 入站批量封送耗时（list->原生缓冲）
    marshal_out_us REAL,                      -- 出站批量封送耗时（原生缓冲->list）
    path           TEXT    NOT NULL,          -- list（两次封送）/ buffer（零拷贝主路径）
    engine         TEXT    NOT NULL,          -- C 内核标识
    created_at     REAL    NOT NULL           -- unix 时间戳
);
"""

_SCHEMA_SCALE = """
CREATE TABLE IF NOT EXISTS rotate_scale_bench (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    n           INTEGER NOT NULL,             -- 档位条数
    k           INTEGER NOT NULL,
    med_us      REAL    NOT NULL,             -- 多次计时中位数（微秒）
    min_us      REAL    NOT NULL,
    budget_us   REAL,                         -- 该档预算（微秒），NULL 表示无硬预算
    passed      INTEGER NOT NULL,             -- 1/0
    ns_per_elem REAL,
    engine      TEXT    NOT NULL,
    created_at  REAL    NOT NULL
);
"""


class RotateStore(object):
    """基准表薄封装；每个方法开短连接，配合 ThreadingHTTPServer。"""

    def __init__(self, path):
        self.path = path
        parent = os.path.dirname(os.path.abspath(path))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        self._init_conn()

    def _connect(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_conn(self):
        conn = self._connect()
        try:
            conn.execute(_SCHEMA_BATCH)
            conn.execute(_SCHEMA_SCALE)
            conn.commit()
        finally:
            conn.close()

    def record_batch(self, batch_no, k, k_norm, n, elapsed_us, path,
                     marshal_in_us=None, marshal_out_us=None, engine=ALGO_ID):
        conn = self._connect()
        try:
            cur = conn.execute(
                "INSERT INTO rotate_batch"
                "(batch_no,k,k_norm,n,rotated,elapsed_us,marshal_in_us,"
                " marshal_out_us,path,engine,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (int(batch_no), int(k), int(k_norm), int(n), int(n),
                 float(elapsed_us),
                 None if marshal_in_us is None else float(marshal_in_us),
                 None if marshal_out_us is None else float(marshal_out_us),
                 path, engine, time.time()),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def record_scale(self, n, k, med_us, min_us, budget_us, passed,
                     ns_per_elem, engine=ALGO_ID):
        conn = self._connect()
        try:
            cur = conn.execute(
                "INSERT INTO rotate_scale_bench"
                "(n,k,med_us,min_us,budget_us,passed,ns_per_elem,engine,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (int(n), int(k), float(med_us), float(min_us),
                 None if budget_us is None else float(budget_us),
                 1 if passed else 0,
                 None if ns_per_elem is None else float(ns_per_elem),
                 engine, time.time()),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def recent_batches(self, limit=50):
        limit = max(1, min(1000, int(limit)))
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM rotate_batch ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def recent_scale(self, limit=200):
        limit = max(1, min(1000, int(limit)))
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM rotate_scale_bench ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def stats(self):
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS batches, COALESCE(SUM(rotated),0) AS total_rotated,"
                " COALESCE(SUM(n),0) AS total_rows, COALESCE(AVG(elapsed_us),0) AS avg_us,"
                " COALESCE(MIN(elapsed_us),0) AS min_us, COALESCE(MAX(elapsed_us),0) AS max_us"
                " FROM rotate_batch"
            ).fetchone()
            return dict(row)
        finally:
            conn.close()


def demo_data(n, batch_hint=0):
    """与验收脚本一致的窄域演示数据，便于人工核对旋转排列。"""
    return [(i * 37 + batch_hint * 101) % 1000 for i in range(n)]


class RotateService(object):
    """常驻旋转引擎：跑批、分段计时、把每批条数与耗时写入基准表。

    一把锁串行化对常驻引擎/缓冲的使用（HTTP 是多线程服务器）。
    """

    def __init__(self, store, algo="fast"):
        self.store = store
        self.engine = rotate_lab.RotateEngine(algo=algo)
        self.algo = algo
        self._batch_no = 0
        self._lock = threading.Lock()

    def _next_batch_no(self):
        self._batch_no += 1
        return self._batch_no

    def run_batch(self, seq, k):
        """list 路径：list->array（封送1）-> C 原地旋转 -> list（封送2）。

        返回与落库行同构的 dict；result 是完整旋转结果。
        """
        n = len(seq)
        k = int(k)
        with self._lock:
            batch_no = self._next_batch_no()
            t0 = time.perf_counter_ns()
            buf = __import__("array").array("i", seq)   # 封送 1：整块转换
            t1 = time.perf_counter_ns()
            k_norm = self.engine.rotate_buffer(buf, k)  # 唯一一次 C 内核入口
            t2 = time.perf_counter_ns()
            result = buf.tolist()                      # 封送 2：整块转回 list
            t3 = time.perf_counter_ns()

            marshal_in_us = (t1 - t0) / 1000.0
            elapsed_us = (t2 - t1) / 1000.0
            marshal_out_us = (t3 - t2) / 1000.0
            row_id = self.store.record_batch(
                batch_no, k, k_norm, n, elapsed_us, "list",
                marshal_in_us=marshal_in_us, marshal_out_us=marshal_out_us,
                engine=ALGO_ID,
            )
        return {
            "id": row_id,
            "batch_no": batch_no,
            "k": k,
            "k_norm": k_norm,
            "n": n,
            "rotated": n,
            "elapsed_us": elapsed_us,
            "marshal_in_us": marshal_in_us,
            "marshal_out_us": marshal_out_us,
            "path": "list",
            "engine": ALGO_ID,
            "result": result,
        }

    def run_buffer_batch(self, buf, k):
        """零拷贝主路径：入站已是 array('i')，直接交给 C 内核原地旋转。

        旋转段即“转一次”的服务端计时口径；不做逐元素封送，marshal 记 0。
        """
        import array as _array
        if not isinstance(buf, _array.array) or buf.typecode != "i":
            raise TypeError("run_buffer_batch 需要 typecode='i' 的 array.array")
        n = len(buf)
        k = int(k)
        with self._lock:
            batch_no = self._next_batch_no()
            t0 = time.perf_counter_ns()
            k_norm = self.engine.rotate_buffer(buf, k)
            t1 = time.perf_counter_ns()
            elapsed_us = (t1 - t0) / 1000.0
            row_id = self.store.record_batch(
                batch_no, k, k_norm, n, elapsed_us, "buffer",
                marshal_in_us=0.0, marshal_out_us=0.0,
                engine=ALGO_ID,
            )
        return {
            "id": row_id,
            "batch_no": batch_no,
            "k": k,
            "k_norm": k_norm,
            "n": n,
            "rotated": n,
            "elapsed_us": elapsed_us,
            "marshal_in_us": 0.0,
            "marshal_out_us": 0.0,
            "path": "buffer",
            "engine": ALGO_ID,
            "result": buf,
        }


def make_server(store, host="127.0.0.1", port=8000, static_dir=None,
                service=None):
    """构造 HTTP 服务：前端按接口看每批转了多少；POST 可触发跑批。"""
    if static_dir is None:
        static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "..", "bench")
    index_path = os.path.abspath(os.path.join(static_dir, "index.html"))
    if service is None:
        service = RotateService(store)

    class Handler(BaseHTTPRequestHandler):
        server_version = "RotateBatch/1.0"

        def _send(self, payload, code=200):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, path):
            try:
                with open(path, "rb") as f:
                    body = f.read()
            except OSError:
                self._send({"error": "not found"}, 404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _limit(self):
            if "?" not in self.path:
                return 50
            for kv in self.path.split("?", 1)[1].split("&"):
                if kv.startswith("limit="):
                    try:
                        return max(1, min(1000, int(kv.split("=", 1)[1])))
                    except ValueError:
                        pass
            return 50

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html") and os.path.exists(index_path):
                self._send_file(index_path)
            elif path == "/health":
                self._send({"status": "ok", "engine": ALGO_ID})
            elif path in ("/api/batches", "/batches"):
                self._send({"batches": store.recent_batches(self._limit())})
            elif path in ("/api/benchmarks", "/benchmarks"):
                rows = store.recent_batches(self._limit())
                self._send({"benchmarks": rows, "batches": rows})
            elif path == "/api/stats" or path == "/stats":
                self._send(store.stats())
            elif path in ("/api/scale", "/scale"):
                self._send({"scale": store.recent_scale(self._limit())})
            else:
                self._send({"error": "not found", "path": path}, 404)

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            if path in ("/api/rotate", "/api/batches", "/batches", "/rotate"):
                self._handle_rotate()
            elif path in ("/api/scale-sweep", "/scale-sweep"):
                self._handle_scale_sweep()
            else:
                self._send({"error": "not found"}, 404)

        def _read_json(self):
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length) if length else b"{}"
            return json.loads(raw.decode("utf-8") or "{}")

        def _handle_rotate(self):
            try:
                body = self._read_json()
            except (ValueError, json.JSONDecodeError):
                self._send({"error": "请求体不是合法 JSON"}, 400)
                return
            try:
                k = int(body.get("k", 5))
                if k < 0:
                    raise ValueError("k 不能为负")
                if isinstance(body.get("data"), list):
                    seq = body["data"]
                    if len(seq) > 200000:
                        self._send({"error": "HTTP 演示接口单批最多 200000 条；"
                                             "更大规模请用 bench/scale_sweep_rotate.py"}, 413)
                        return
                    if any(not isinstance(x, int) or isinstance(x, bool) for x in seq):
                        raise ValueError("data 必须是整数数组")
                else:
                    n = int(body.get("n", 2000))
                    n = max(0, min(100000, n))
                    seq = demo_data(n, int(body.get("batch_hint", 0)))
                out = service.run_batch(seq, k)
            except (TypeError, ValueError) as exc:
                self._send({"error": "参数非法: %s" % exc}, 400)
                return
            full = bool(body.get("full"))
            resp = {k_: v for k_, v in out.items() if k_ != "result"}
            resp["first10"] = out["result"][:10]
            resp["last10"] = out["result"][-10:]
            if full:
                resp["result"] = out["result"]
            self._send(resp, 201)

        def _handle_scale_sweep(self):
            """轻量逐档扫描（默认到 100k），结果落 rotate_scale_bench。"""
            try:
                body = self._read_json()
            except (ValueError, json.JSONDecodeError):
                body = {}
            try:
                sizes = body.get("sizes") or [2000, 10000, 100000]
                sizes = [max(1, min(100000, int(n))) for n in sizes][:8]
                k = int(body.get("k", 5))
            except (TypeError, ValueError) as exc:
                self._send({"error": "参数非法: %s" % exc}, 400)
                return
            import array as _array
            import statistics
            results = []
            for n in sizes:
                buf = _array.array("i", demo_data(n))
                reps = max(5, 200000 // n)
                service.engine.rotate_buffer(buf, k)  # warmup
                samples = []
                for _ in range(reps):
                    t0 = time.perf_counter_ns()
                    service.engine.rotate_buffer(buf, k)
                    samples.append(time.perf_counter_ns() - t0)
                samples.sort()
                med_us = samples[len(samples) // 2] / 1000.0
                min_us = samples[0] / 1000.0
                ns_per_elem = med_us * 1000.0 / n
                budget = None
                passed = 1
                if n == 2000:
                    budget = 5.0
                    passed = int(med_us <= budget)
                store.record_scale(n, k, med_us, min_us, budget, passed, ns_per_elem)
                results.append({"n": n, "med_us": med_us, "min_us": min_us,
                                "ns_per_elem": ns_per_elem, "passed": bool(passed)})
            self._send({"scale": results}, 201)

        def log_message(self, fmt, *args):
            pass  # 安静；演示输出由 bench/run_rotate_server.py 负责

    return ThreadingHTTPServer((host, port), Handler)


def main():
    """直接启动：python3 -I python/server.py [--port 8000] [--db ...]"""
    import argparse
    ap = argparse.ArgumentParser(description="旋转批处理基准服务")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--db", default=os.path.join(_ROOT, "build", "rotate_bench.db"))
    ap.add_argument("--algo", default="fast", choices=rotate_lab.ALGOS)
    args = ap.parse_args()
    store = RotateStore(args.db)
    service = RotateService(store, algo=args.algo)
    httpd = make_server(store, host=args.host, port=args.port, service=service)
    print("旋转批处理服务：http://%s:%d/  （DB: %s，引擎 %s）"
          % (args.host, args.port, os.path.abspath(args.db), ALGO_ID))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        httpd.shutdown()


if __name__ == "__main__":
    main()
