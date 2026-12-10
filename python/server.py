# -*- coding: utf-8 -*-
"""排序批处理服务：高速基数排序跑在服务端批处理路径上，每批耗时落 SQLite
基准表，前端通过 HTTP 接口按批次查看“每批排了多少条、排了多久”。

对应任务要求：
  * 排序走 ``sort_lab.SortEngine``（C LSD 基数内核 + ctypes 整批绑定），
    list 路径整批恰好两次批量封送（list->array、array->list）、一次 C 入口，
    C 内核 0 堆分配（静态 BSS 工作区）；
  * 每批一条记录写入 sqlite 的 ``sort_batch`` 基准表（标准库，无外部依赖），
    四点规模扫描写入 ``sort_scale_bench``；
  * ``make_server`` 提供只读/触发接口与 ``bench/index.html`` 仪表盘：
      GET  /                      前端页面
      GET  /health                健康检查
      GET  /api/batches           每批记录（前端主接口，别名 /batches、/api/benchmarks）
      GET  /api/stats             聚合：批数、累计条数、耗时分布
      GET  /api/scale             逐档规模基准记录
      POST /api/sort              触发一批排序并落库（别名 /api/batches、/sort）
      POST /api/scale-sweep       跑一次 2k/20k/200k/1M 四点扫描并落规模表

三层可单独使用：SortStore（表读写）/ SortService（跑批+分段计时+落库）/
make_server（HTTP + 静态页）。直接启动：python3 -I python/server.py --port 8000
"""
import array
import json
import os
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import sort_lab

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ALGO_ID = sort_lab.ENGINE_ID  # "radix-lsd-u8u16-msd-v1"

_SCHEMA_BATCH = """
CREATE TABLE IF NOT EXISTS sort_batch (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_no       INTEGER NOT NULL,          -- 服务内单调递增的批次号
    kind           TEXT    NOT NULL,          -- data（显式上报）或数据分布名
    n              INTEGER NOT NULL,          -- 本批输入条数
    elapsed_us     REAL    NOT NULL,          -- 纯 C 排序段耗时（微秒，含 ctypes 调用）
    marshal_in_us  REAL,                      -- 入站批量封送 list->array
    marshal_out_us REAL,                      -- 出站批量封送 array->list
    total_us       REAL,                     -- 整批端到端（两次封送 + 排序）
    path           TEXT    NOT NULL,          -- list（两次封送）/ buffer（零拷贝）
    engine         TEXT    NOT NULL,          -- C 内核标识
    created_at     REAL    NOT NULL           -- unix 时间戳
);
"""

_SCHEMA_SCALE = """
CREATE TABLE IF NOT EXISTS sort_scale_bench (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    n           INTEGER NOT NULL,             -- 档位条数（四点之一）
    kind        TEXT    NOT NULL,             -- 数据分布
    med_us      REAL    NOT NULL,             -- 多次计时中位数（微秒）
    min_us      REAL    NOT NULL,
    budget_us   REAL,                         -- 该档预算（微秒），NULL 表示无硬预算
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

    def record_batch(self, batch_no, kind, n, elapsed_us, path,
                     marshal_in_us=None, marshal_out_us=None, total_us=None,
                     engine=ALGO_ID):
        conn = self._connect()
        try:
            cur = conn.execute(
                "INSERT INTO sort_batch"
                "(batch_no,kind,n,elapsed_us,marshal_in_us,marshal_out_us,"
                " total_us,path,engine,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (int(batch_no), str(kind), int(n), float(elapsed_us),
                 None if marshal_in_us is None else float(marshal_in_us),
                 None if marshal_out_us is None else float(marshal_out_us),
                 None if total_us is None else float(total_us),
                 path, engine, time.time()),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def record_scale(self, n, kind, med_us, min_us, budget_us, passed,
                     ns_per_elem, engine=ALGO_ID):
        conn = self._connect()
        try:
            cur = conn.execute(
                "INSERT INTO sort_scale_bench"
                "(n,kind,med_us,min_us,budget_us,passed,ns_per_elem,engine,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (int(n), str(kind), float(med_us), float(min_us),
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
        limit = max(1, min(1000, int(limit)))
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM sort_scale_bench ORDER BY id DESC LIMIT ?",
                (limit,),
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
                " COALESCE(MAX(elapsed_us),0) AS max_us"
                " FROM sort_batch"
            ).fetchone()
            return dict(row)
        finally:
            conn.close()


def demo_data(n, kind="canonical", seed=20261211, batch_hint=0):
    """与验收脚本同构的演示数据；batch_hint 仅用于随机分布换种子。"""
    if kind in ("rand32", "rand_pm500k", "narrow", "rand100k") and batch_hint:
        return sort_lab.gen_data(n, kind, seed=seed + batch_hint * 7919)
    return sort_lab.gen_data(n, kind, seed=seed)


class SortService(object):
    """常驻排序引擎：跑批、分段计时、把每批条数与耗时写入基准表。

    一把锁串行化对常驻引擎/C 静态工作区的使用（HTTP 是多线程服务器）。
    """

    def __init__(self, store):
        self.store = store
        self.engine = sort_lab.SortEngine()
        self._batch_no = 0
        self._lock = threading.Lock()

    def _next_batch_no(self):
        self._batch_no += 1
        return self._batch_no

    def run_batch(self, seq, kind="data"):
        """list 路径：list->array（封送1）-> C 原地排序（计时段）-> list（封送2）。

        返回与落库行同构的 dict；result 是完整升序结果。
        """
        n = len(seq)
        with self._lock:
            batch_no = self._next_batch_no()
            t0 = time.perf_counter_ns()
            buf = array.array("i", seq)          # 封送 1：整块转换
            t1 = time.perf_counter_ns()
            self.engine.sort_buffer(buf)         # 唯一一次 C 内核入口（计时口径）
            t2 = time.perf_counter_ns()
            result = buf.tolist()                # 封送 2：整块转回 list
            t3 = time.perf_counter_ns()

            marshal_in_us = (t1 - t0) / 1000.0
            elapsed_us = (t2 - t1) / 1000.0
            marshal_out_us = (t3 - t2) / 1000.0
            total_us = (t3 - t0) / 1000.0
            row_id = self.store.record_batch(
                batch_no, kind, n, elapsed_us, "list",
                marshal_in_us=marshal_in_us, marshal_out_us=marshal_out_us,
                total_us=total_us, engine=ALGO_ID,
            )
        return {
            "id": row_id,
            "batch_no": batch_no,
            "kind": kind,
            "n": n,
            "elapsed_us": elapsed_us,
            "marshal_in_us": marshal_in_us,
            "marshal_out_us": marshal_out_us,
            "total_us": total_us,
            "path": "list",
            "engine": ALGO_ID,
            "result": result,
        }

    def run_buffer_batch(self, buf, kind="buffer"):
        """零拷贝主路径：入站已是 array('i')，直接交 C 内核原地排序。

        排序段即“排一次”的服务端计时口径；不做封送，marshal 记 0。
        """
        if not isinstance(buf, array.array) or buf.typecode != "i":
            raise TypeError("run_buffer_batch 需要 typecode='i' 的 array.array")
        n = len(buf)
        with self._lock:
            batch_no = self._next_batch_no()
            t0 = time.perf_counter_ns()
            self.engine.sort_buffer(buf)
            t1 = time.perf_counter_ns()
            elapsed_us = (t1 - t0) / 1000.0
            row_id = self.store.record_batch(
                batch_no, kind, n, elapsed_us, "buffer",
                marshal_in_us=0.0, marshal_out_us=0.0, total_us=elapsed_us,
                engine=ALGO_ID,
            )
        return {
            "id": row_id,
            "batch_no": batch_no,
            "kind": kind,
            "n": n,
            "elapsed_us": elapsed_us,
            "marshal_in_us": 0.0,
            "marshal_out_us": 0.0,
            "total_us": elapsed_us,
            "path": "buffer",
            "engine": ALGO_ID,
            "result": buf,
        }

    def run_scale_sweep(self, sizes=None, kind="canonical"):
        """逐档中位数扫描并落 sort_scale_bench；返回每档结果 dict。"""
        if sizes is None:
            sizes = list(sort_lab.POINTS)
        results = []
        with self._lock:
            for n in sizes:
                n = int(n)
                data = demo_data(n, kind)
                src = array.array("i", data)
                reps = max(7, min(201, 200_000 // max(1, n)))
                # warmup（计时区外重置）
                warm = array.array("i", src)
                self.engine.sort_buffer(warm)
                samples = []
                for _ in range(reps):
                    buf = array.array("i", src)   # 计时区外的整块装载
                    t0 = time.perf_counter_ns()
                    self.engine.sort_buffer(buf)
                    samples.append(time.perf_counter_ns() - t0)
                samples.sort()
                med_us = samples[len(samples) // 2] / 1000.0
                min_us = samples[0] / 1000.0
                ns_per_elem = med_us * 1000.0 / n
                budget = sort_lab.BUDGET_US.get(n)
                passed = 1 if (budget is None or med_us <= budget) else 0
                row_id = self.store.record_scale(
                    n, kind, med_us, min_us, budget, passed, ns_per_elem,
                    engine=ALGO_ID,
                )
                results.append({
                    "id": row_id, "n": n, "kind": kind,
                    "med_us": round(med_us, 3), "min_us": round(min_us, 3),
                    "budget_us": budget, "passed": bool(passed),
                    "ns_per_elem": round(ns_per_elem, 3), "reps": reps,
                })
        return results


def make_server(store, host="127.0.0.1", port=8000, static_dir=None,
                service=None):
    """构造 HTTP 服务：前端按接口看每批排了多久；POST 可触发跑批/扫描。"""
    if static_dir is None:
        static_dir = os.path.join(_ROOT, "bench")
    index_path = os.path.abspath(os.path.join(static_dir, "index.html"))
    if service is None:
        service = SortService(store)

    class Handler(BaseHTTPRequestHandler):
        server_version = "SortBatch/1.0"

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
                if isinstance(body.get("data"), list):
                    seq = body["data"]
                    if len(seq) > 1_000_000:
                        self._send({"error": "HTTP 演示接口单批最多 1,000,000 条；"
                                             "更大规模请用 bench/accept_sort.py"}, 413)
                        return
                    if any(not isinstance(x, int) or isinstance(x, bool) for x in seq):
                        raise ValueError("data 必须是整数数组（不能含布尔值）")
                    kind = "data"
                else:
                    n = int(body.get("n", 2000))
                    n = max(1, min(1_000_000, n))
                    kind = str(body.get("kind", "canonical"))
                    if kind not in sort_lab.KINDS:
                        raise ValueError("未知数据分布 %r，可选 %s"
                                         % (kind, "/".join(sort_lab.KINDS)))
                    seed = int(body.get("seed", 20261211))
                    seq = demo_data(n, kind, seed=seed,
                                    batch_hint=int(body.get("batch_hint", 0)))
                out = service.run_batch(seq, kind=kind)
            except (TypeError, ValueError) as exc:
                self._send({"error": "参数非法: %s" % exc}, 400)
                return
            full = bool(body.get("full"))
            resp = {k_: v for k_, v in out.items() if k_ != "result"}
            result = out["result"]
            resp["first10"] = list(result[:10])
            resp["last10"] = list(result[-10:])
            if full:
                resp["result"] = list(result)
            self._send(resp, 201)

        def _handle_scale_sweep(self):
            try:
                body = self._read_json()
            except (ValueError, json.JSONDecodeError):
                body = {}
            try:
                sizes = body.get("sizes") or list(sort_lab.POINTS)
                sizes = [max(1, min(1_000_000, int(n))) for n in sizes][:8]
                kind = str(body.get("kind", "canonical"))
                if kind not in sort_lab.KINDS:
                    raise ValueError("未知数据分布 %r" % kind)
            except (TypeError, ValueError) as exc:
                self._send({"error": "参数非法: %s" % exc}, 400)
                return
            results = service.run_scale_sweep(sizes, kind=kind)
            self._send({"scale": results}, 201)

        def log_message(self, fmt, *args):
            pass  # 安静；启动横幅由 bench/run_sort_server.py 负责

    return ThreadingHTTPServer((host, port), Handler)


def main():
    import argparse
    ap = argparse.ArgumentParser(description="排序批处理基准服务（C 基数内核 + SQLite 基准表）")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--db", default=os.path.join(_ROOT, "build", "sort_bench.db"))
    args = ap.parse_args()
    store = SortStore(args.db)
    service = SortService(store)
    httpd = make_server(store, host=args.host, port=args.port, service=service)
    print("排序批处理服务：http://%s:%d/  （DB: %s，引擎 %s）"
          % (args.host, args.port, os.path.abspath(args.db), ALGO_ID))
    print("接口：GET /api/batches /api/stats /api/scale；POST /api/sort /api/scale-sweep")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        httpd.shutdown()


if __name__ == "__main__":
    main()
