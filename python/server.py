# -*- coding: utf-8 -*-
"""批处理分割服务：服务端批处理路径 + 耗时落基准表 + 前端按接口查看每批多久。

对应需求的三个落点：
  * 分割跑在服务端的批处理路径上（常驻 BatchSplitter，缓冲跨批复用）；
  * 每批耗时写入数据库的基准表（sqlite，标准库，无外部依赖）；
  * 前端通过 HTTP 接口按批次查看每批分了多久。

分层：
  BenchmarkStore —— 基准表读写（sqlite）
  SplitService   —— 持有 BatchSplitter，分割并分段计时、落库
  make_server    —— http.server 只读接口，返回基准表记录
"""
import array
import json
import os
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import perf1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS split_benchmark (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_no       INTEGER NOT NULL,      -- 第几批
    n              INTEGER NOT NULL,      -- 本批条数
    pivot          INTEGER NOT NULL,      -- 本批分割基准
    elapsed_us     REAL    NOT NULL,      -- 本批分割耗时（微秒，纯 C 分割段）
    marshal_in_us  REAL,                  -- 入站批量封送耗时
    marshal_out_us REAL,                  -- 出站批量封送耗时
    nless          INTEGER NOT NULL,      -- 分出来的小于基准的个数
    created_at     REAL    NOT NULL       -- unix 时间戳
);
"""


class BenchmarkStore(object):
    """基准表的薄封装。连接按线程创建，配合 ThreadingHTTPServer 使用。"""

    def __init__(self, path):
        self.path = path
        parent = os.path.dirname(os.path.abspath(path))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent)
        conn = self._connect()
        try:
            conn.execute(_SCHEMA)
            conn.commit()
        finally:
            conn.close()

    def _connect(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def record(self, batch_no, n, pivot, elapsed_us, nless,
               marshal_in_us=None, marshal_out_us=None):
        conn = self._connect()
        try:
            cur = conn.execute(
                "INSERT INTO split_benchmark"
                "(batch_no,n,pivot,elapsed_us,marshal_in_us,marshal_out_us,nless,created_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (batch_no, n, pivot, elapsed_us, marshal_in_us, marshal_out_us,
                 nless, time.time()),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def recent(self, limit=50):
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM split_benchmark ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def latest_id(self):
        conn = self._connect()
        try:
            row = conn.execute("SELECT COALESCE(MAX(id),0) FROM split_benchmark").fetchone()
            return int(row[0])
        finally:
            conn.close()

    def stats(self):
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS batches, COALESCE(SUM(n),0) AS total_rows, "
                "AVG(elapsed_us) AS avg_us, MIN(elapsed_us) AS min_us, "
                "MAX(elapsed_us) AS max_us FROM split_benchmark"
            ).fetchone()
            return dict(row)
        finally:
            conn.close()


class SplitService(object):
    """常驻分割器：每批数据原地分割、分段计时，并把耗时写入基准表。"""

    def __init__(self, store):
        self.store = store
        self.splitter = perf1.BatchSplitter()
        self._batch_no = 0

    def run_batch(self, seq, pivot):
        """跑一批：load（封送 1）-> split -> to_lists（封送 2），分段计时并落库。

        返回 dict：两半结果 + 各段耗时 + 表行 id。
        elapsed_us 只覆盖纯 C 分割段，是服务端关心的"分一批多久"。
        """
        self._batch_no += 1
        n = len(seq)
        t0 = time.perf_counter_ns()
        self.splitter.load(seq)
        t1 = time.perf_counter_ns()
        nless = self.splitter.split(pivot)
        t2 = time.perf_counter_ns()
        less, ge = self.splitter.to_lists(nless)
        t3 = time.perf_counter_ns()

        elapsed_us = (t2 - t1) / 1000.0
        row_id = self.store.record(
            self._batch_no, n, pivot, elapsed_us, nless,
            marshal_in_us=(t1 - t0) / 1000.0,
            marshal_out_us=(t3 - t2) / 1000.0,
        )
        return {
            "id": row_id,
            "batch_no": self._batch_no,
            "n": n,
            "pivot": pivot,
            "nless": nless,
            "elapsed_us": elapsed_us,
            "less": less,
            "ge": ge,
        }

    def run_buffer_batch(self, buf, pivot):
        """零拷贝主路径：入站数据已是 array('i')，原地分割后计时落库。

        分割段不做任何封送；marshalling 字段记 0。结果就在 buf 内。
        """
        if not isinstance(buf, array.array) or buf.typecode != "i":
            raise TypeError("run_buffer_batch 需要 typecode='i' 的 array.array")
        self._batch_no += 1
        n = len(buf)
        t0 = time.perf_counter_ns()
        nless = self.splitter.split_buffer(buf, pivot)
        t1 = time.perf_counter_ns()
        elapsed_us = (t1 - t0) / 1000.0
        row_id = self.store.record(self._batch_no, n, pivot, elapsed_us, nless,
                                   marshal_in_us=0.0, marshal_out_us=0.0)
        return {
            "id": row_id,
            "batch_no": self._batch_no,
            "n": n,
            "pivot": pivot,
            "nless": nless,
            "elapsed_us": elapsed_us,
            "marshal_in_us": 0.0,
            "marshal_out_us": 0.0,
            "buffer": buf,
        }

    def run_bytes_batch(self, data, pivot):
        """服务端批处理主路径：入站负载是 int32 字节（bytes/bytearray）。

        恰好两次批量字节搬运（进/出各一次），中间原地分割；分割段计时。
        返回两半 bytes 与表行 id。
        """
        self._batch_no += 1
        t0 = time.perf_counter_ns()
        n = self.splitter.load_bytes(data)          # 封送 1
        t1 = time.perf_counter_ns()
        nless = self.splitter.split(pivot)          # 原地分割
        t2 = time.perf_counter_ns()
        less, ge = self.splitter.to_bytes(nless)    # 封送 2
        t3 = time.perf_counter_ns()
        elapsed_us = (t2 - t1) / 1000.0
        row_id = self.store.record(
            self._batch_no, n, pivot, elapsed_us, nless,
            marshal_in_us=(t1 - t0) / 1000.0,
            marshal_out_us=(t3 - t2) / 1000.0,
        )
        return {
            "id": row_id,
            "batch_no": self._batch_no,
            "n": n,
            "pivot": pivot,
            "nless": nless,
            "elapsed_us": elapsed_us,
            "less": less,
            "ge": ge,
        }


def _json(payload):
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def make_server(store, host="127.0.0.1", port=8000, static_dir=None):
    """构造只读 HTTP 服务：前端按接口查看每批耗时。

    static_dir 下若有 index.html，则在 GET / 与 /index.html 返回该页面。
    """
    if static_dir is None:
        static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "..", "bench")
    index_path = os.path.abspath(os.path.join(static_dir, "index.html"))
    cache = {}

    class Handler(BaseHTTPRequestHandler):
        def _send_bytes(self, body, ctype, code=200):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, payload, code=200):
            self._send_bytes(_json(payload), "application/json; charset=utf-8", code)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                try:
                    with open(index_path, "rb") as f:
                        self._send_bytes(f.read(), "text/html; charset=utf-8")
                except OSError:
                    self._send_json({"error": "index.html not found"}, 404)
            elif path == "/health":
                self._send_json({"status": "ok",
                                 "database": os.path.abspath(store.path)})
            elif path == "/benchmarks":
                limit = 50
                if "?" in self.path:
                    for kv in self.path.split("?", 1)[1].split("&"):
                        if kv.startswith("limit="):
                            try:
                                limit = max(1, min(1000, int(kv.split("=", 1)[1])))
                            except ValueError:
                                pass
                self._send_bytes(self._benchmarks_json(limit),
                                 "application/json; charset=utf-8")
            elif path == "/stats":
                self._send_json(store.stats())
            else:
                self._send_json({"error": "not found"}, 404)

        def _benchmarks_json(self, limit):
            # 只读响应缓存：最新行 id 没变就直接复用上次的字节串，
            # 前端每 3 秒轮询时不反复做 JSON 序列化和查询。
            latest = store.latest_id()
            key = (limit, latest)
            body = cache.get(key)
            if body is None:
                rows = store.recent(limit)
                body = _json({"benchmarks": rows, "version": latest})
                cache.clear()          # 只留最新版本，缓存大小恒为 1 条
                cache[key] = body
            return body

        def log_message(self, fmt, *args):  # 安静一点
            pass

    return ThreadingHTTPServer((host, port), Handler)
