# -*- coding: utf-8 -*-
"""下界索引服务：服务端索引路径上跑 lower_bound，把每次落点写入 sqlite 基准表，
并通过只读/查询 HTTP 接口供前端查看"每次查到哪"。

三层：
  QueryStore      —— sqlite 基准表 lb_query_log 的读写（标准库，无外部依赖）
  LBQueryService  —— 持有常驻 LowerBoundIndex；单查/整批查、计时、落点落库
  make_server     —— http.server（Threading）JSON 接口 + 前端静态页

接口：
  GET  /health             健康检查 + 表长
  GET  /api/table          基准表内容（默认 n=2000，供前端画落点条）
  GET  /api/queries?limit  最近查询记录（按 id 倒序）
  GET  /api/stats          聚合：查询数、落点分布桶、延迟、越界（落末尾）次数
  POST /api/query          {"key": int}            单次查询并落库
  POST /api/batch          {"keys": [int, ...]}    整批查询（两次封送）并逐条落库
  GET  /                    前端页面 bench/lb_index.html
"""
import json
import os
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import lbfast

_SCHEMA = """
CREATE TABLE IF NOT EXISTS lb_query_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_no    INTEGER NOT NULL DEFAULT 0,   -- 所属批次（单查为 0）
    table_n     INTEGER NOT NULL,              -- 基准表长度 n
    key         INTEGER NOT NULL,             -- 查询值（int32 域）
    position    INTEGER NOT NULL,             -- lower_bound 落点 [0,n]；=n 表示大于所有元素
    latency_ns  REAL,                          -- 本次调用/摊薄耗时（纳秒）
    path        TEXT NOT NULL DEFAULT 'index',-- index / batch
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lbq_batch ON lb_query_log(batch_no);
CREATE INDEX IF NOT EXISTS idx_lbq_position ON lb_query_log(position);
"""

INT32_MIN = -(2 ** 31)
INT32_MAX = 2 ** 31 - 1


def default_table(n=2000):
    """任务书同款有序表：lab 基线生成式 (i*37)%1000 排序；n=2000 时每值两个。"""
    return sorted((i * 37) % 1000 for i in range(n))


class QueryStore(object):
    """落点基准表的薄封装；每个方法自行开连接，配合 ThreadingHTTPServer。"""

    def __init__(self, path):
        self.path = path
        parent = os.path.dirname(os.path.abspath(path))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent)
        conn = self._connect()
        try:
            conn.executescript(_SCHEMA)
            conn.commit()
        finally:
            conn.close()

    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def record(self, table_n, key, position, latency_ns, path,
               batch_no=0, created_at=None):
        conn = self._connect()
        try:
            cur = conn.execute(
                "INSERT INTO lb_query_log"
                "(batch_no,table_n,key,position,latency_ns,path,created_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (batch_no, table_n, key, position, latency_ns, path,
                 created_at if created_at is not None else time.time()),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def record_batch(self, table_n, items, batch_no):
        """items: [(key, position, latency_ns, path), ...]，整批一个事务落库。"""
        if not items:
            return 0
        conn = self._connect()
        try:
            now = time.time()
            conn.executemany(
                "INSERT INTO lb_query_log"
                "(batch_no,table_n,key,position,latency_ns,path,created_at)"
                " VALUES (?,?,?,?,?,?,?)",
                [(batch_no, table_n, k, p, ns, path, now)
                 for (k, p, ns, path) in items],
            )
            conn.commit()
            return len(items)
        finally:
            conn.close()

    def recent(self, limit=50):
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT id,batch_no,table_n,key,position,latency_ns,path,created_at"
                " FROM lb_query_log ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def stats(self):
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS queries,"
                " COUNT(DISTINCT batch_no) AS batches,"
                " MAX(table_n) AS table_n,"
                " AVG(latency_ns) AS avg_ns, MIN(latency_ns) AS min_ns,"
                " MAX(latency_ns) AS max_ns,"
                " SUM(CASE WHEN position=table_n THEN 1 ELSE 0 END) AS at_end"
                " FROM lb_query_log"
            ).fetchone()
            d = dict(row)
            # 落点直方图：按 [0,n] 等宽 10 桶
            n = d["table_n"] or 0
            buckets = [0] * 10
            if n:
                for r in conn.execute("SELECT position FROM lb_query_log"):
                    b = min(9, int(r["position"]) * 10 // (n + 1))
                    buckets[b] += 1
            d["position_hist"] = buckets
            return d
        finally:
            conn.close()

    def clear(self):
        conn = self._connect()
        try:
            conn.execute("DELETE FROM lb_query_log")
            conn.commit()
        finally:
            conn.close()


class LBQueryService(object):
    """持有常驻索引；所有查询走 C 索引路径并把落点写入基准表。"""

    def __init__(self, store, table=None, table_name="mod37_2000"):
        self.store = store
        self.table = default_table() if table is None else list(table)
        self.table_name = table_name
        self.n = len(self.table)
        self.idx = lbfast.LowerBoundIndex(self.table)
        self._batch_no = 0

    def close(self):
        self.idx.close()

    @staticmethod
    def validate_key(key):
        if isinstance(key, bool) or not isinstance(key, int):
            raise ValueError("key 必须是整数")
        if key < INT32_MIN or key > INT32_MAX:
            raise ValueError("key 超出 int32 范围 [%d,%d]" % (INT32_MIN, INT32_MAX))
        return key

    def query(self, key, persist=True):
        """单次查询：计时（含一次 ctypes 调用）-> 落点 -> 落库。"""
        key = self.validate_key(key)
        t0 = time.perf_counter_ns()
        pos = self.idx.query(key)
        dt_ns = time.perf_counter_ns() - t0
        row_id = None
        if persist:
            row_id = self.store.record(self.n, key, pos, float(dt_ns), "index")
        return {"id": row_id, "key": key, "position": pos, "n": self.n,
                "at_end": pos == self.n, "latency_ns": float(dt_ns)}

    def query_batch(self, keys, persist=True):
        """整批查询：两次批量封送 + 一次 C 批量调用；逐条落点落库。"""
        keys = [self.validate_key(k) for k in keys]
        self._batch_no += 1
        batch_no = self._batch_no
        t0 = time.perf_counter_ns()
        positions = self.idx.batch(keys)  # load(封送1) -> C 批查 -> results(封送2)
        total_ns = time.perf_counter_ns() - t0
        per_ns = total_ns / max(1, len(keys))
        items = [(k, p, per_ns, "batch") for k, p in zip(keys, positions)]
        nrows = self.store.record_batch(self.n, items, batch_no) if persist else 0
        return {
            "batch_no": batch_no, "m": len(keys), "n": self.n,
            "total_ns": float(total_ns), "ns_per_query": float(per_ns),
            "rows_logged": nrows,
            "results": [{"key": k, "position": p, "at_end": p == self.n}
                        for k, p in zip(keys, positions)],
        }

    def seed(self, n_queries=10000, seed=20261211):
        """生成一条贴近真实的查询流并以整批方式落库（含边界/表内值/随机）。"""
        import random
        rng = random.Random(seed)
        keys = []
        for i in range(n_queries):
            r = rng.random()
            if r < 0.02:
                keys.append(rng.choice([INT32_MIN, -10 ** 9, -1, 1000, 10 ** 9, INT32_MAX]))
            elif r < 0.5:
                keys.append(self.table[rng.randrange(self.n)])      # 精确命中表内值
            else:
                keys.append(rng.randrange(-50, 1050))               # 模 1000 值域附近
        return self.query_batch(keys)


def make_server(store, service, host="127.0.0.1", port=8010, static_dir=None):
    if static_dir is None:
        static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bench")
    index_path = os.path.abspath(os.path.join(static_dir, "lb_index.html"))

    class Handler(BaseHTTPRequestHandler):
        server_version = "LBLab/2.0"

        def _send(self, payload, code=200, ctype="application/json; charset=utf-8"):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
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

        def _json_body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
                return data if isinstance(data, dict) else {}
            except (ValueError, UnicodeDecodeError):
                return None

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            query = {}
            if "?" in self.path:
                for kv in self.path.split("?", 1)[1].split("&"):
                    if "=" in kv:
                        k, v = kv.split("=", 1)
                        query[k] = v
            try:
                if path in ("/", "/index.html"):
                    self._send_file(index_path)
                elif path == "/health":
                    self._send({"status": "ok", "table_n": service.n,
                                "table_name": service.table_name})
                elif path == "/api/table":
                    self._send({"n": service.n, "name": service.table_name,
                                "values": service.table})
                elif path == "/api/queries":
                    limit = max(1, min(1000, int(query.get("limit", "50"))))
                    self._send({"queries": store.recent(limit), "limit": limit})
                elif path == "/api/stats":
                    self._send(store.stats())
                else:
                    self._send({"error": "not found", "path": path}, 404)
            except Exception as e:  # 服务端不应因单个请求挂掉
                self._send({"error": "%s: %s" % (type(e).__name__, e)}, 500)

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            data = self._json_body()
            if data is None:
                self._send({"error": "请求体不是合法 JSON 对象"}, 400)
                return
            try:
                if path == "/api/query":
                    if "key" not in data:
                        self._send({"error": "缺少 key 字段"}, 400)
                        return
                    self._send(service.query(data["key"]))
                elif path == "/api/batch":
                    keys = data.get("keys")
                    if not isinstance(keys, list) or not keys:
                        self._send({"error": "keys 必须是非空数组"}, 400)
                        return
                    if len(keys) > 100000:
                        self._send({"error": "单批最多 100000 个 key"}, 413)
                        return
                    self._send(service.query_batch(keys))
                else:
                    self._send({"error": "not found", "path": path}, 404)
            except ValueError as e:
                self._send({"error": str(e)}, 400)
            except Exception as e:
                self._send({"error": "%s: %s" % (type(e).__name__, e)}, 500)

        def log_message(self, fmt, *args):
            pass  # 演示服务保持安静；需要访问日志可打开

    return ThreadingHTTPServer((host, port), Handler)
