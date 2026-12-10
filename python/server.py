# -*- coding: utf-8 -*-
"""批处理排序服务：批量排序 + 计时落基准表 + HTTP 只读接口。

设计对应需求：
  * 排序跑在服务端批处理路径上（常驻 BatchSorter，缓冲跨批复用）；
  * 每批耗时记录落到数据库的基准表（sqlite，标准库，无外部依赖）；
  * 前端通过 HTTP 接口按批次查看每批跑了多久。

模块分三层，各自可单独使用：
  BenchmarkStore  —— 基准表读写（sqlite）
  SortService     —— 持有 BatchSorter，排序并计时、落库
  make_server     —— http.server 只读接口，返回基准表记录
"""
import json
import os
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import perf1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sort_benchmark (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_no    INTEGER NOT NULL,          -- 第几批
    n           INTEGER NOT NULL,          -- 本批条数
    algorithm   TEXT    NOT NULL,          -- radix / introsort
    elapsed_us  REAL    NOT NULL,          -- 本批排序耗时（微秒）
    marshal_in_us  REAL,                   -- 入站批量封送耗时
    marshal_out_us REAL,                   -- 出站批量封送耗时
    created_at  REAL    NOT NULL           -- unix 时间戳
);
"""


class BenchmarkStore(object):
    """基准表的薄封装。连接按线程创建，配合 ThreadingHTTPServer 使用。"""

    def __init__(self, path):
        self.path = path
        parent = os.path.dirname(os.path.abspath(path))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent)
        self._init_conn()

    def _connect(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_conn(self):
        conn = self._connect()
        try:
            conn.execute(_SCHEMA)
            conn.commit()
        finally:
            conn.close()

    def record(self, batch_no, n, algorithm, elapsed_us,
               marshal_in_us=None, marshal_out_us=None):
        conn = self._connect()
        try:
            cur = conn.execute(
                "INSERT INTO sort_benchmark"
                "(batch_no,n,algorithm,elapsed_us,marshal_in_us,marshal_out_us,created_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (batch_no, n, algorithm, elapsed_us,
                 marshal_in_us, marshal_out_us, time.time()),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def recent(self, limit=50):
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM sort_benchmark ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def stats(self):
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS batches, COALESCE(SUM(n),0) AS total_rows, "
                "AVG(elapsed_us) AS avg_us, MIN(elapsed_us) AS min_us, "
                "MAX(elapsed_us) AS max_us FROM sort_benchmark"
            ).fetchone()
            return dict(row)
        finally:
            conn.close()


class SortService(object):
    """常驻排序器：每批数据排序、分段计时，并把耗时写入基准表。"""

    def __init__(self, store, algorithm="radix"):
        self.store = store
        self.sorter = perf1.BatchSorter(algorithm=algorithm)
        self._batch_no = 0

    def run_batch(self, seq):
        """跑一批：load（封送1）-> sort -> to_list（封送2），分段计时并落库。

        返回 dict：结果 + 各段耗时 + 表行 id。计时只覆盖批处理路径本身。
        """
        self._batch_no += 1
        n = len(seq)

        t0 = time.perf_counter_ns()
        self.sorter.load(seq)                 # 第一次批量封送
        t1 = time.perf_counter_ns()
        self.sorter.sort()                    # C 原地排序
        t2 = time.perf_counter_ns()
        result = self.sorter.to_list()        # 第二次批量封送
        t3 = time.perf_counter_ns()

        marshal_in_us = (t1 - t0) / 1000.0
        elapsed_us = (t2 - t1) / 1000.0       # 纯排序（服务端真正关心的"排一次"）
        marshal_out_us = (t3 - t2) / 1000.0

        row_id = self.store.record(
            self._batch_no, n, self.sorter.algorithm, elapsed_us,
            marshal_in_us, marshal_out_us,
        )
        return {
            "id": row_id,
            "batch_no": self._batch_no,
            "n": n,
            "algorithm": self.sorter.algorithm,
            "elapsed_us": elapsed_us,
            "marshal_in_us": marshal_in_us,
            "marshal_out_us": marshal_out_us,
            "result": result,
        }

    def run_buffer_batch(self, buf):
        """零拷贝主路径：入站数据已是 array('i')，原地排序后计时落库。

        排序段不做任何逐元素封送；marshalling 字段记 0 以体现该路径免封送。
        返回与 run_batch 同构的 dict（不含 result 拷贝，结果就在 buf 内）。
        """
        import array as _array
        if not isinstance(buf, _array.array) or buf.typecode != "i":
            raise TypeError("run_buffer_batch 需要 typecode='i' 的 array.array")
        self._batch_no += 1
        n = len(buf)
        t0 = time.perf_counter_ns()
        self.sorter.sort_buffer(buf)
        t1 = time.perf_counter_ns()
        elapsed_us = (t1 - t0) / 1000.0
        row_id = self.store.record(
            self._batch_no, n, self.sorter.algorithm, elapsed_us, 0.0, 0.0,
        )
        return {
            "id": row_id,
            "batch_no": self._batch_no,
            "n": n,
            "algorithm": self.sorter.algorithm,
            "elapsed_us": elapsed_us,
            "marshal_in_us": 0.0,
            "marshal_out_us": 0.0,
            "result": buf,
        }


def make_server(store, host="127.0.0.1", port=8000, static_dir=None):
    """构造只读 HTTP 服务：前端按接口查看每批耗时。

    static_dir 下若有 index.html，则在 GET / 与 /index.html 返回该页面。
    """
    if static_dir is None:
        static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "..", "bench")
    index_path = os.path.abspath(os.path.join(static_dir, "index.html"))

    class Handler(BaseHTTPRequestHandler):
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

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html") and os.path.exists(index_path):
                self._send_file(index_path)
            elif path == "/health":
                self._send({"status": "ok"})
            elif path == "/benchmarks":
                limit = 50
                if "?" in self.path:
                    for kv in self.path.split("?", 1)[1].split("&"):
                        if kv.startswith("limit="):
                            try:
                                limit = max(1, min(1000, int(kv.split("=", 1)[1])))
                            except ValueError:
                                pass
                self._send({"benchmarks": store.recent(limit)})
            elif path == "/stats":
                self._send(store.stats())
            else:
                self._send({"error": "not found"}, 404)

        def log_message(self, fmt, *args):  # 安静一点
            pass

    return ThreadingHTTPServer((host, port), Handler)
