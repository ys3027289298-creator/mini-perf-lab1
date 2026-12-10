# -*- coding: utf-8 -*-
"""服务端采样路径：确定性洗牌 + 种子落采样表 + HTTP 只读/触发接口。

对应需求闭环：
  * 洗牌跑在服务端采样路径上，统一走 ``perf1.BatchShuffler``（C 确定性核心，
    整批两次批量封送，缓冲跨批复用）；
  * 每批的种子、总条数、实际打乱条数、采样数、分段耗时写入 sqlite 的
    ``sample_batch`` 采样表（标准库，无外部依赖）。种子是洗牌结果可复现的
    唯一依据：同一批数据 + 同一个种子，任何时候重跑都得到同一顺序，
    上游据此分片就不会再出现“同批两次落到不同片”；
  * 前端通过 ``GET /samples``（及别名 ``/batches``、``/benchmarks``）按批次
    查看每批打了多少条、用的什么种子、耗时多少；``GET /`` 返回仪表盘页面；
  * ``POST /samples`` 可触发一批演示/真实数据洗牌并落库。

三层可单独使用：
  SamplingStore   —— 采样表读写（sqlite）
  SamplingService —— 持有常驻 BatchShuffler，跑批、计时、落库（带锁串行化）
  make_server     —— http.server 接口与静态仪表盘
"""
import json
import os
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import perf1

# 规范算法标识，随每批落库，便于核对“这批是不是走的确定性核心”
ALGO_ID = "splitmix64-fy-lm64"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sample_batch (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_no       INTEGER NOT NULL,          -- 第几批（服务内单调递增）
    seed           TEXT    NOT NULL,          -- 本批 64 位种子的十进制串（保真，不受 sqlite 有符号 64 位限制）
    seed_hex       TEXT    NOT NULL,          -- 同一种子的 0x 十六进制，前端展示用
    n              INTEGER NOT NULL,          -- 本批候选总条数
    shuffled       INTEGER NOT NULL,          -- 实际打乱条数（排列保证 == n）
    sample_k       INTEGER,                   -- 打乱后抽取的条数；NULL 表示整批打乱
    elapsed_us     REAL    NOT NULL,          -- 纯洗牌段耗时（微秒，含 FFI/包装）
    marshal_in_us  REAL,                      -- 入站批量封送耗时
    marshal_out_us REAL,                      -- 出站批量封送耗时
    algo           TEXT    NOT NULL,          -- 洗牌算法标识
    created_at     REAL    NOT NULL           -- unix 时间戳
);
"""


def seed_hex(seed):
    return "0x%016x" % (int(seed) & perf1.MASK64)


class SamplingStore(object):
    """采样表薄封装；每个方法开一个短连接，配合 ThreadingHTTPServer。"""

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

    def record(self, batch_no, seed, n, shuffled, elapsed_us,
               sample_k=None, marshal_in_us=None, marshal_out_us=None,
               algo=ALGO_ID):
        seed64 = perf1.normalize_seed(seed)
        conn = self._connect()
        try:
            cur = conn.execute(
                "INSERT INTO sample_batch"
                "(batch_no,seed,seed_hex,n,shuffled,sample_k,elapsed_us,"
                " marshal_in_us,marshal_out_us,algo,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (batch_no, str(seed64), seed_hex(seed64), int(n), int(shuffled),
                 None if sample_k is None else int(sample_k), float(elapsed_us),
                 None if marshal_in_us is None else float(marshal_in_us),
                 None if marshal_out_us is None else float(marshal_out_us),
                 algo, time.time()),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def recent(self, limit=50):
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM sample_batch ORDER BY id DESC LIMIT ?",
                (max(1, min(1000, int(limit))),),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def stats(self):
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS batches,"
                " COALESCE(SUM(shuffled),0) AS total_shuffled,"
                " COALESCE(SUM(n),0) AS total_rows,"
                " COUNT(DISTINCT seed) AS distinct_seeds,"
                " COALESCE(AVG(elapsed_us),0) AS avg_us,"
                " COALESCE(MIN(elapsed_us),0) AS min_us,"
                " COALESCE(MAX(elapsed_us),0) AS max_us"
                " FROM sample_batch"
            ).fetchone()
            return dict(row)
        finally:
            conn.close()


class SamplingService(object):
    """常驻洗牌器的采样服务：每批确定性洗牌、分段计时、种子与计数落库。"""

    def __init__(self, store):
        self.store = store
        self.shuffler = perf1.BatchShuffler()
        self._batch_no = 0
        self._lock = threading.Lock()  # 常驻 work 缓冲不能被并发批次交叉使用

    def _next_batch_no(self):
        self._batch_no += 1
        return self._batch_no

    def run_batch(self, seq, seed, sample_k=None):
        """list 路径：load（封送1）-> shuffle -> to_list（封送2），分段计时落库。

        返回 dict；``result`` 是完整洗牌结果，``sampled`` 是打乱后取前 sample_k 条。
        """
        seed64 = perf1.normalize_seed(seed)
        n = len(seq)
        with self._lock:
            batch_no = self._next_batch_no()
            t0 = time.perf_counter_ns()
            self.shuffler.load(seq)
            t1 = time.perf_counter_ns()
            self.shuffler.shuffle(seed64)
            t2 = time.perf_counter_ns()
            result = self.shuffler.to_list()
            t3 = time.perf_counter_ns()

            marshal_in_us = (t1 - t0) / 1000.0
            elapsed_us = (t2 - t1) / 1000.0
            marshal_out_us = (t3 - t2) / 1000.0
            row_id = self.store.record(
                batch_no, seed64, n, n, elapsed_us,
                sample_k=sample_k, marshal_in_us=marshal_in_us,
                marshal_out_us=marshal_out_us,
            )
        sampled = result[:sample_k] if sample_k is not None else None
        return {
            "id": row_id,
            "batch_no": batch_no,
            "seed": seed64,
            "seed_hex": seed_hex(seed64),
            "n": n,
            "shuffled": n,
            "sample_k": sample_k,
            "elapsed_us": elapsed_us,
            "marshal_in_us": marshal_in_us,
            "marshal_out_us": marshal_out_us,
            "algo": ALGO_ID,
            "result": result,
            "sampled": sampled,
        }

    def run_buffer_batch(self, buf, seed, sample_k=None):
        """零拷贝主路径：调用方持有 array('i')，原地洗牌后计时落库。

        洗牌段不做逐元素封送，marshal 字段记 0。返回结构与 run_batch 同构，
        ``result`` 即调用方的 buf（原地已乱序）。
        """
        import array as _array
        if not isinstance(buf, _array.array) or buf.typecode != "i":
            raise TypeError("run_buffer_batch 需要 typecode='i' 的 array.array")
        seed64 = perf1.normalize_seed(seed)
        n = len(buf)
        with self._lock:
            batch_no = self._next_batch_no()
            t0 = time.perf_counter_ns()
            self.shuffler.shuffle_buffer(buf, seed64)
            t1 = time.perf_counter_ns()
            elapsed_us = (t1 - t0) / 1000.0
            row_id = self.store.record(
                batch_no, seed64, n, n, elapsed_us,
                sample_k=sample_k, marshal_in_us=0.0, marshal_out_us=0.0,
            )
        return {
            "id": row_id,
            "batch_no": batch_no,
            "seed": seed64,
            "seed_hex": seed_hex(seed64),
            "n": n,
            "shuffled": n,
            "sample_k": sample_k,
            "elapsed_us": elapsed_us,
            "marshal_in_us": 0.0,
            "marshal_out_us": 0.0,
            "algo": ALGO_ID,
            "result": buf,
            "sampled": list(buf[:sample_k]) if sample_k is not None else None,
        }


def demo_data(n, batch_hint=0):
    """与 bench 一致的演示数据：窄域重复值，便于核对排列。"""
    return [(i * 37 + batch_hint * 101) % 1000 for i in range(n)]


def make_server(store, host="127.0.0.1", port=8000, static_dir=None,
                service=None):
    """构造 HTTP 服务：前端按接口看每批打了多少；POST /samples 触发跑批。"""
    if static_dir is None:
        static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "..", "bench")
    index_path = os.path.abspath(os.path.join(static_dir, "index.html"))
    if service is None:
        service = SamplingService(store)

    class Handler(BaseHTTPRequestHandler):
        server_version = "ShuffleSample/1.0"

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
                self._send({"status": "ok", "algo": ALGO_ID})
            elif path == "/samples":
                self._send({"samples": store.recent(self._limit())})
            elif path in ("/batches", "/benchmarks"):
                # 兼容不同接口命名习惯：同一采样表记录
                rows = store.recent(self._limit())
                key = "batches" if path == "/batches" else "benchmarks"
                self._send({key: rows, "samples": rows})
            elif path == "/stats":
                self._send(store.stats())
            else:
                self._send({"error": "not found"}, 404)

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            if path not in ("/samples", "/batches"):
                self._send({"error": "not found"}, 404)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b"{}"
                body = json.loads(raw.decode("utf-8") or "{}")
            except (ValueError, json.JSONDecodeError):
                self._send({"error": "请求体不是合法 JSON"}, 400)
                return
            try:
                if isinstance(body.get("data"), list):
                    seq = body["data"]
                    if len(seq) > 200000:
                        self._send({"error": "HTTP 演示接口单批最多 200000 条"}, 413)
                        return
                else:
                    n = int(body.get("n", 2000))
                    n = max(0, min(100000, n))
                    seq = demo_data(n, int(body.get("batch_hint", 0)))
                seed = body.get("seed", None)
                if seed is None:
                    seed = int.from_bytes(os.urandom(8), "little")
                seed = int(seed)
                sample_k = body.get("sample_k")
                if sample_k is not None:
                    sample_k = max(0, min(len(seq), int(sample_k)))
                out = service.run_batch(seq, seed, sample_k=sample_k)
            except (TypeError, ValueError) as exc:
                self._send({"error": "参数非法: %s" % exc}, 400)
                return
            # HTTP 响应只回元数据 + 前 10 条预览，避免大响应体
            full = bool(body.get("full"))
            resp = {k: v for k, v in out.items() if k != "result"}
            resp["first10"] = out["result"][:10]
            if full:
                resp["result"] = out["result"]
            self._send(resp, 201)

        def log_message(self, fmt, *args):
            pass  # 安静一点；演示输出由 run_server.py 负责

    return ThreadingHTTPServer((host, port), Handler)
