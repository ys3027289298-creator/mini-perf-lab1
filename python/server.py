# -*- coding: utf-8 -*-
"""快排批处理服务：快速 Introsort 跑在服务端批处理路径上，每批耗时落
SQLite 基准表，前端通过 HTTP 接口按批次查看“每批排了多少条、什么分布、
纯 C 排序段耗时多少”。

对应任务最后一段的部署要求：
  * 排序走 ``quick_lab.QuickEngine``（C 原地快排内核 + ctypes 整批绑定，
    list 路径整批两次批量封送，内核零堆分配）；
  * 每批一条记录写入 sqlite 的 ``sort_batch`` 基准表，逐档扫描写入
    ``sort_scale_bench``；
  * ``make_server`` 提供只读/触发接口与 ``bench/index.html`` 仪表盘：
      GET  /                前端页面
      GET  /health           健康检查
      GET  /api/batches      每批记录（别名 /batches、/api/benchmarks）
      GET  /api/stats        聚合：批数、累计条数、耗时分布
      GET  /api/scale        逐档规模基准记录
      POST /api/sort         触发一批排序并落库（别名 /api/batches、/sort）
      POST /api/scale-sweep  跑一次逐档扫描并落规模基准表

三层可单独使用：SortStore（表读写）/ SortService（跑批+分段计时+落库）/
make_server（HTTP + 静态页）。仅用 Python 标准库。
"""
import array
import json
import os
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# 支持 `python3 -I python/server.py` 直接启动（-I 隐含 -P，不把脚本目录
# 放入 sys.path）；由 bench/run_quick_server.py 启动时此插入幂等无害。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import quick_lab as ql  # noqa: E402

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALGO_ID = ql.ENGINE_ID

_SCHEMA_BATCH = """
CREATE TABLE IF NOT EXISTS sort_batch (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_no       INTEGER NOT NULL,          -- 服务内单调递增批次号
    pattern        TEXT    NOT NULL,          -- canonical/sorted/reverse/rand32/.../custom
    n              INTEGER NOT NULL,          -- 本批条数
    elapsed_us     REAL    NOT NULL,          -- 纯 C 快排段耗时（微秒，含一次 ctypes 调用）
    marshal_in_us  REAL,                      -- 入站批量封送 list->array
    marshal_out_us REAL,                      -- 出站批量封送 array->list
    total_us       REAL,                      -- 含两次封送的端到端耗时
    path           TEXT    NOT NULL,          -- list（两次封送）/ buffer（零拷贝主路径）
    correct        INTEGER NOT NULL,          -- 1=与 sorted 逐元素一致
    engine         TEXT    NOT NULL,          -- C 内核标识
    created_at     REAL    NOT NULL           -- unix 时间戳
);
"""

_SCHEMA_SCALE = """
CREATE TABLE IF NOT EXISTS sort_scale_bench (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    n           INTEGER NOT NULL,             -- 档位条数
    pattern     TEXT    NOT NULL,             -- 分布
    med_us      REAL    NOT NULL,             -- 多次计时中位数（微秒，C 段）
    min_us      REAL    NOT NULL,             -- 最小样本（最接近无噪声的“排一次”）
    budget_us   REAL,                         -- 该档硬预算（微秒），NULL 表示无
    passed      INTEGER NOT NULL,             -- 1/0
    ns_per_elem REAL,
    engine      TEXT    NOT NULL,
    created_at  REAL    NOT NULL
);
"""


class SortStore(object):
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

    def record_batch(self, batch_no, pattern, n, elapsed_us, path, correct,
                     marshal_in_us=None, marshal_out_us=None, total_us=None,
                     engine=ALGO_ID):
        conn = self._connect()
        try:
            cur = conn.execute(
                "INSERT INTO sort_batch"
                "(batch_no,pattern,n,elapsed_us,marshal_in_us,marshal_out_us,"
                " total_us,path,correct,engine,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (int(batch_no), str(pattern), int(n), float(elapsed_us),
                 None if marshal_in_us is None else float(marshal_in_us),
                 None if marshal_out_us is None else float(marshal_out_us),
                 None if total_us is None else float(total_us),
                 str(path), 1 if correct else 0, engine, time.time()),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def record_scale(self, n, pattern, med_us, min_us, budget_us, passed,
                     ns_per_elem, engine=ALGO_ID):
        conn = self._connect()
        try:
            cur = conn.execute(
                "INSERT INTO sort_scale_bench"
                "(n,pattern,med_us,min_us,budget_us,passed,ns_per_elem,engine,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (int(n), str(pattern), float(med_us), float(min_us),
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
                "SELECT * FROM sort_batch ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def recent_scale(self, limit=200):
        limit = max(1, min(2000, int(limit)))
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM sort_scale_bench ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def stats(self):
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS batches, COALESCE(SUM(n),0) AS total_rows,"
                " COALESCE(AVG(elapsed_us),0) AS avg_us,"
                " COALESCE(MIN(elapsed_us),0) AS min_us,"
                " COALESCE(MAX(elapsed_us),0) AS max_us,"
                " SUM(CASE WHEN correct=1 THEN 1 ELSE 0 END) AS correct_batches"
                " FROM sort_batch"
            ).fetchone()
            return dict(row)
        finally:
            conn.close()


def demo_data(n, pattern="canonical", batch_hint=0):
    """接口在只给 n+pattern 时生成的确定性演示数据。"""
    if pattern == "canonical":
        return [((i + batch_hint * 101) * 37) % 1000 for i in range(n)]
    gen = ql.PATTERNS.get(pattern)
    if gen is None:
        raise ValueError("未知分布 %r" % pattern)
    if pattern == "rand32":
        return ql.random_data(n, seed=20261211 + batch_hint)
    return gen(n)


class SortService(object):
    """常驻排序引擎：跑批、分段计时、把每批条数与耗时写入基准表。

    一把锁串行化对常驻引擎/缓冲的使用（HTTP 是多线程服务器）。
    """

    def __init__(self, store, kernel="fast"):
        self.store = store
        self.engine = ql.QuickEngine(kernel)
        self.kernel = kernel
        self._batch_no = 0
        self._lock = threading.Lock()

    def _next_batch_no(self):
        self._batch_no += 1
        return self._batch_no

    def run_batch(self, seq, pattern="custom", check=True):
        """list 路径：list->array（封送1）-> C 原地快排 -> list（封送2）。

        返回与落库行同构的 dict；result 是完整排序结果（默认不回传，
        由 HTTP 层按 full 参数决定）。
        """
        n = len(seq)
        with self._lock:
            batch_no = self._next_batch_no()
            t0 = time.perf_counter_ns()
            buf = array.array("i", seq)            # 封送 1
            t1 = time.perf_counter_ns()
            self.engine.sort_buffer(buf)           # 唯一 C 内核入口（计时段）
            t2 = time.perf_counter_ns()
            result = buf.tolist()                  # 封送 2
            t3 = time.perf_counter_ns()

            marshal_in_us = (t1 - t0) / 1000.0
            elapsed_us = (t2 - t1) / 1000.0
            marshal_out_us = (t3 - t2) / 1000.0
            total_us = (t3 - t0) / 1000.0
            correct = (result == sorted(seq)) if check else True
            row_id = self.store.record_batch(
                batch_no, pattern, n, elapsed_us, "list", correct,
                marshal_in_us=marshal_in_us, marshal_out_us=marshal_out_us,
                total_us=total_us, engine=self.engine.kernel_id,
            )
        return {
            "id": row_id,
            "batch_no": batch_no,
            "pattern": pattern,
            "n": n,
            "elapsed_us": elapsed_us,
            "marshal_in_us": marshal_in_us,
            "marshal_out_us": marshal_out_us,
            "total_us": total_us,
            "path": "list",
            "correct": bool(correct),
            "engine": self.engine.kernel_id,
            "result": result,
        }

    def run_buffer_batch(self, buf, pattern="buffer", check=False):
        """零拷贝主路径：入站已是 array('i')，直接交给 C 内核原地排序。"""
        n = len(buf)
        with self._lock:
            batch_no = self._next_batch_no()
            t0 = time.perf_counter_ns()
            self.engine.sort_buffer(buf)
            t1 = time.perf_counter_ns()
            elapsed_us = (t1 - t0) / 1000.0
            correct = True
            if check:
                correct = list(buf) == sorted(buf)
            row_id = self.store.record_batch(
                batch_no, pattern, n, elapsed_us, "buffer", correct,
                marshal_in_us=0.0, marshal_out_us=0.0, total_us=elapsed_us,
                engine=self.engine.kernel_id,
            )
        return {
            "id": row_id,
            "batch_no": batch_no,
            "pattern": pattern,
            "n": n,
            "elapsed_us": elapsed_us,
            "marshal_in_us": 0.0,
            "marshal_out_us": 0.0,
            "total_us": elapsed_us,
            "path": "buffer",
            "correct": bool(correct),
            "engine": self.engine.kernel_id,
        }


def make_server(store, host="127.0.0.1", port=8000, static_dir=None,
                service=None):
    """构造 HTTP 服务：前端按接口看每批排了多久；POST 可触发跑批。"""
    if static_dir is None:
        static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "..", "bench")
    index_path = os.path.abspath(os.path.join(static_dir, "index.html"))
    if service is None:
        service = SortService(store)

    class Handler(BaseHTTPRequestHandler):
        server_version = "QuickSortBatch/1.0"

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
            elif path in ("/api/stats", "/stats"):
                self._send(store.stats())
            elif path in ("/api/scale", "/scale"):
                self._send({"scale": store.recent_scale(self._limit())})
            else:
                self._send({"error": "not found", "path": path}, 404)

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            if path in ("/api/sort", "/api/batches", "/batches", "/sort"):
                self._handle_sort()
            elif path in ("/api/scale-sweep", "/scale-sweep"):
                self._handle_scale_sweep()
            else:
                self._send({"error": "not found"}, 404)

        def _read_json(self):
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length) if length else b"{}"
            return json.loads(raw.decode("utf-8") or "{}")

        def _handle_sort(self):
            try:
                body = self._read_json()
            except (ValueError, json.JSONDecodeError):
                self._send({"error": "请求体不是合法 JSON"}, 400)
                return
            try:
                pattern = str(body.get("pattern", "canonical"))
                if isinstance(body.get("data"), list):
                    seq = body["data"]
                    if len(seq) > 200000:
                        self._send({"error": "HTTP 演示接口单批最多 200000 条；"
                                             "更大规模请用 bench/scale_sweep_quick.py"}, 413)
                        return
                    if any(not isinstance(x, int) or isinstance(x, bool) for x in seq):
                        raise ValueError("data 必须是整数数组")
                    pattern = "custom"
                else:
                    n = int(body.get("n", 2000))
                    n = max(0, min(200000, n))
                    if pattern not in ql.PATTERNS and pattern != "canonical":
                        raise ValueError("未知分布 %r" % pattern)
                    seq = demo_data(n, pattern, int(body.get("batch_hint", 0)))
            except (TypeError, ValueError) as exc:
                self._send({"error": "参数非法: %s" % exc}, 400)
                return
            try:
                out = service.run_batch(seq, pattern=pattern,
                                        check=bool(body.get("check", True)))
            except Exception as exc:  # 服务端不把异常栈抛给前端
                self._send({"error": "排序失败: %s" % exc}, 500)
                return
            full = bool(body.get("full"))
            resp = {k: v for k, v in out.items() if k != "result"}
            resp["first10"] = out["result"][:10]
            resp["last10"] = out["result"][-10:]
            if full:
                resp["result"] = out["result"]
            self._send(resp, 201)

        def _handle_scale_sweep(self):
            """轻量逐档扫描（默认 2k/20k/200k/1M），结果落 sort_scale_bench。"""
            try:
                body = self._read_json()
            except (ValueError, json.JSONDecodeError):
                body = {}
            try:
                sizes = body.get("sizes") or [2000, 20000, 200000, 1_000_000]
                sizes = [max(1, min(1_000_000, int(n))) for n in sizes][:8]
                pattern = str(body.get("pattern", "canonical"))
                if pattern not in ql.PATTERNS:
                    raise ValueError("未知分布 %r" % pattern)
            except (TypeError, ValueError) as exc:
                self._send({"error": "参数非法: %s" % exc}, 400)
                return
            import statistics
            results = []
            for n in sizes:
                seq = ql.PATTERNS[pattern](n)
                pristine = array.array("i", seq)
                work = array.array("i", seq)
                reps = max(5, min(201, 200_000 // max(1, n)))
                service.engine.sort_buffer(work)  # warmup
                samples = []
                for _ in range(reps):
                    work = array.array("i", pristine)  # 拷贝在计时外
                    t0 = time.perf_counter_ns()
                    service.engine.sort_buffer(work)
                    samples.append((time.perf_counter_ns() - t0) / 1000.0)
                samples.sort()
                med_us = samples[len(samples) // 2]
                min_us = samples[0]
                ns_per_elem = med_us * 1000.0 / n
                budget = 40.0 if n == 2000 else (50_000.0 if n == 1_000_000 else None)
                passed = (min_us <= budget) if budget else True
                store.record_scale(n, pattern, med_us, min_us, budget,
                                   passed, ns_per_elem)
                results.append({"n": n, "pattern": pattern, "med_us": med_us,
                                "min_us": min_us, "ns_per_elem": ns_per_elem,
                                "budget_us": budget, "passed": bool(passed)})
            self._send({"scale": results}, 201)

        def log_message(self, fmt, *args):
            pass  # 安静；演示输出由 bench/run_quick_server.py 负责

    return ThreadingHTTPServer((host, port), Handler)


def main():
    """直接启动：python3 -I python/server.py [--port 8000] [--db ...]"""
    import argparse
    ap = argparse.ArgumentParser(description="快排批处理基准服务")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--db", default=os.path.join(_ROOT, "build", "quick_bench.db"))
    ap.add_argument("--kernel", default="fast", choices=["fast", "abi", "naive"])
    args = ap.parse_args()
    store = SortStore(args.db)
    service = SortService(store, kernel=args.kernel)
    httpd = make_server(store, host=args.host, port=args.port, service=service)
    print("快排批处理服务：http://%s:%d/  （DB: %s，引擎 %s）"
          % (args.host, args.port, os.path.abspath(args.db), ALGO_ID))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        httpd.shutdown()


if __name__ == "__main__":
    main()
