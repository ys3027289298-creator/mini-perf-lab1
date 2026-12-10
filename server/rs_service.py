#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""区间和统计服务（题面服务端落地链路）。

场景：区间和在服务端统计路径上使用——上报的整数数组注册为数据集时，
经一次 p1_rs_build 建成常驻 C 堆的 int64 前缀表；前端/统计任务按批
提交区间（一批可达一万个），服务端经一次 p1_rs_batch 取回全部和，
把“批次 + 每个区间的端点与和”写入 SQLite 统计表；前端按接口查看
每批的明细与历史。

仅依赖标准库（http.server / sqlite3 / json / ctypes 绑定），
与仓库其它环节一致：先 `make` 构建 libperf1.so。

接口：
  GET  /api/health                 健康/引擎/封送计数
  GET  /api/datasets               已注册数据集（含内置 demo-2000）
  POST /api/datasets              {"id"?,"name"?,"values":[int,...]}
  POST /api/datasets/<id>/batches  {"intervals":[[lo,hi],...]}
  POST /api/datasets/<id>/stress   {"k":10000,"seed":7}  服务端造 K 个区间
  GET  /api/batches?dataset_id=&limit=   批次历史（统计表）
  GET  /api/batches/<bid>          某批的全部区间和明细
  GET  /                            无依赖前端页面 server/static/index.html

用法：
  python3 -I server/rs_service.py --host 127.0.0.1 --port 18097 \
      --db build/server/rs_stats.db
或 bash server/run.sh（环境变量 RS_HOST/RS_PORT/RS_DB 可覆盖）。
"""
import argparse
import json
import os
import re
import sqlite3
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "python"))

import range_sum as rsmod  # noqa: E402
from range_sum import RangeSumTable, FFI_CALLS  # noqa: E402

STATIC_INDEX = os.path.join(HERE, "static", "index.html")
INT32_MIN = -(1 << 31)
INT32_MAX = (1 << 31) - 1
DEMO_N = 2000


def demo_values(n=DEMO_N):
    """与 bench/bench.py、tests 同一套仓库经典数据 (i*37)%1000。"""
    return [(i * 37) % 1000 for i in range(n)]


SCHEMA = """
CREATE TABLE IF NOT EXISTS rs_dataset (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    n           INTEGER NOT NULL,
    heap_bytes  INTEGER NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rs_batch (
    batch_id    TEXT PRIMARY KEY,
    dataset_id  TEXT NOT NULL REFERENCES rs_dataset(id),
    k           INTEGER NOT NULL,
    elapsed_ns  INTEGER NOT NULL,
    ffi_calls   INTEGER NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'api',
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rs_item (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id  TEXT NOT NULL REFERENCES rs_batch(batch_id),
    idx       INTEGER NOT NULL,
    lo        INTEGER NOT NULL,
    hi        INTEGER NOT NULL,
    sum       INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rs_item_batch ON rs_item(batch_id, idx);
CREATE INDEX IF NOT EXISTS idx_rs_batch_ds ON rs_batch(dataset_id, created_at);
"""


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


class RangeSumService:
    def __init__(self, db_path):
        self.db_path = db_path
        if os.path.dirname(db_path):
            os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        self._db.commit()
        self._lock = threading.RLock()
        self._tables = {}          # dataset_id -> RangeSumTable
        self._register_demo()

    # -- 数据集 ---------------------------------------------------------
    def _upsert_dataset_row(self, ds_id, name, n, heap_bytes):
        self._db.execute(
            "INSERT OR REPLACE INTO rs_dataset(id,name,n,heap_bytes,created_at) "
            "VALUES(?,?,?,?,datetime('now'))",
            (ds_id, name, n, heap_bytes))
        self._db.commit()

    def _register_demo(self):
        """启动即注册内置 2000 条演示数据集，前端开箱可用。"""
        with self._lock:
            if "demo-2000" in self._tables:
                return
            values = demo_values()
            t = RangeSumTable(values)
            self._tables["demo-2000"] = t
            self._upsert_dataset_row("demo-2000", "仓库经典数据 (i*37)%1000, n=2000",
                                     t.n, t.heap_bytes())

    def create_dataset(self, values, ds_id=None, name=None):
        if not isinstance(values, list) or not values:
            raise ApiError(400, "values 必须是非空整数数组")
        for i, x in enumerate(values):
            if isinstance(x, bool) or not isinstance(x, int):
                raise ApiError(400, "values[%d] 不是整数" % i)
            if x < INT32_MIN or x > INT32_MAX:
                raise ApiError(400, "values[%d]=%d 超出 int32 范围（本引擎输入为 int32）"
                                    % (i, x))
        with self._lock:
            ds_id = ds_id or ("ds-" + uuid.uuid4().hex[:10])
            if ds_id in self._tables:
                self._tables[ds_id].close()
            t = RangeSumTable(values)   # 第 1 次 FFI：建前缀表
            self._tables[ds_id] = t
            self._upsert_dataset_row(ds_id, name or ("dataset %s" % ds_id),
                                     t.n, t.heap_bytes())
            return {"id": ds_id, "name": name or ("dataset %s" % ds_id),
                    "n": t.n, "heap_bytes": t.heap_bytes()}

    def list_datasets(self):
        with self._lock:
            rows = self._db.execute(
                "SELECT id,name,n,heap_bytes,created_at FROM rs_dataset ORDER BY created_at").fetchall()
            return [{"id": r[0], "name": r[1], "n": r[2], "heap_bytes": r[3],
                     "created_at": r[4], "resident": r[0] in self._tables} for r in rows]

    def _get_table(self, ds_id):
        t = self._tables.get(ds_id)
        if t is None:
            raise ApiError(404, "数据集不存在或未驻留: %s" % ds_id)
        return t

    # -- 批次 -----------------------------------------------------------
    @staticmethod
    def _validate_intervals(intervals, n):
        if not isinstance(intervals, list) or not intervals:
            raise ApiError(400, "intervals 必须是非空 [[lo,hi], ...] 数组")
        out = []
        for i, iv in enumerate(intervals):
            if not isinstance(iv, (list, tuple)) or len(iv) != 2:
                raise ApiError(400, "intervals[%d] 必须是 [lo,hi]" % i)
            lo, hi = iv
            if isinstance(lo, bool) or isinstance(hi, bool) or \
               not isinstance(lo, int) or not isinstance(hi, int):
                raise ApiError(400, "intervals[%d] 端点必须是整数" % i)
            if lo < 0 or hi < 0 or lo > hi or hi > n:
                raise ApiError(400, "intervals[%d]=[%d,%d) 越界（n=%d，要求 0<=lo<=hi<=n）"
                                    % (i, lo, hi, n))
            out.append((lo, hi))
        return out

    @staticmethod
    def _gen_intervals(n, k, seed):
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

    def create_batch(self, ds_id, intervals, kind="api"):
        with self._lock:
            t = self._get_table(ds_id)
            pairs = self._validate_intervals(intervals, t.n)
            before = dict(FFI_CALLS)
            t0 = time.perf_counter_ns()
            sums = t.batch_pairs(pairs)   # 第 2 次 FFI（相对建表）：整批一次
            elapsed = time.perf_counter_ns() - t0
            after = dict(FFI_CALLS)
            ffi_delta = sum(after[k] - before[k]
                            for k in ("p1_rs_build", "p1_rs_query", "p1_rs_batch"))
            batch_id = "b-" + uuid.uuid4().hex[:12]
            created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            self._db.execute(
                "INSERT INTO rs_batch(batch_id,dataset_id,k,elapsed_ns,ffi_calls,kind,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (batch_id, ds_id, len(pairs), elapsed, ffi_delta, kind, created))
            self._db.executemany(
                "INSERT INTO rs_item(batch_id,idx,lo,hi,sum) VALUES(?,?,?,?,?)",
                [(batch_id, i, lo, hi, s) for i, ((lo, hi), s)
                 in enumerate(zip(pairs, sums))])
            self._db.commit()
            return {"batch_id": batch_id, "dataset_id": ds_id, "k": len(pairs),
                    "sums": sums, "intervals": [list(p) for p in pairs],
                    "elapsed_ns": elapsed,
                    "elapsed_us": elapsed / 1000.0,
                    "ns_per_query_python_api": elapsed / len(pairs),
                    "ffi_calls_this_batch": ffi_delta,
                    "marshal_model": "数据集建表 1 次 build FFI + 每批 1 次 batch FFI；"
                                     "一万区间整批端到端恰好 2 次 FFI",
                    "created_at": created}

    def stress_batch(self, ds_id, k=10000, seed=7):
        if not isinstance(k, int) or k < 1 or k > 1_000_000:
            raise ApiError(400, "k 必须是 1..1000000 的整数")
        with self._lock:
            t = self._get_table(ds_id)
            intervals = self._gen_intervals(t.n, k, seed)
        return self.create_batch(ds_id, intervals, kind="stress")

    def list_batches(self, dataset_id=None, limit=100):
        limit = max(1, min(int(limit), 500))
        with self._lock:
            if dataset_id:
                rows = self._db.execute(
                    "SELECT batch_id,dataset_id,k,elapsed_ns,ffi_calls,kind,created_at "
                    "FROM rs_batch WHERE dataset_id=? ORDER BY rowid DESC LIMIT ?",
                    (dataset_id, limit)).fetchall()
            else:
                rows = self._db.execute(
                    "SELECT batch_id,dataset_id,k,elapsed_ns,ffi_calls,kind,created_at "
                    "FROM rs_batch ORDER BY rowid DESC LIMIT ?", (limit,)).fetchall()
            return [{"batch_id": r[0], "dataset_id": r[1], "k": r[2],
                     "elapsed_ns": r[3], "elapsed_us": r[3] / 1000.0,
                     "ns_per_query": r[3] / max(1, r[2]), "ffi_calls": r[4],
                     "kind": r[5], "created_at": r[6]} for r in rows]

    def get_batch(self, batch_id):
        with self._lock:
            b = self._db.execute(
                "SELECT batch_id,dataset_id,k,elapsed_ns,ffi_calls,kind,created_at "
                "FROM rs_batch WHERE batch_id=?", (batch_id,)).fetchone()
            if not b:
                raise ApiError(404, "批次不存在: %s" % batch_id)
            items = self._db.execute(
                "SELECT idx,lo,hi,sum FROM rs_item WHERE batch_id=? ORDER BY idx",
                (batch_id,)).fetchall()
            return {"batch_id": b[0], "dataset_id": b[1], "k": b[2],
                    "elapsed_ns": b[3], "elapsed_us": b[3] / 1000.0,
                    "ns_per_query": b[3] / max(1, b[2]), "ffi_calls": b[4],
                    "kind": b[5], "created_at": b[6],
                    "items": [{"idx": i[0], "lo": i[1], "hi": i[2], "sum": i[3]}
                              for i in items]}

    def health(self):
        with self._lock:
            n_ds = len(self._tables)
        return {"ok": True, "impl": "p1_rs prefix-sum (int64)",
                "engine": "include/p1_rs.h + src/p1_rs.c via ctypes",
                "ffi_calls": dict(FFI_CALLS), "datasets_resident": n_ds,
                "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

    def close(self):
        with self._lock:
            for t in self._tables.values():
                t.close()
            self._tables.clear()
            self._db.close()


def make_handler(service):
    class Handler(BaseHTTPRequestHandler):
        server_version = "RsStats/1.0"

        def log_message(self, fmt, *args):
            sys.stderr.write("[rs-service] %s - %s\n" % (self.address_string(), fmt % args))

        def _send_json(self, obj, status=200):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, path):
            try:
                with open(path, "rb") as f:
                    body = f.read()
            except OSError:
                self._send_json({"error": "index.html missing"}, 500)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            if length > 64 * 1024 * 1024:
                raise ApiError(413, "请求体超过 64MiB")
            raw = self.rfile.read(length)
            try:
                obj = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise ApiError(400, "请求体不是合法 JSON")
            if not isinstance(obj, dict):
                raise ApiError(400, "JSON 顶层必须是对象")
            return obj

        def do_GET(self):
            try:
                parsed = urlparse(self.path)
                path = parsed.path
                q = parse_qs(parsed.query)
                if path == "/api/health":
                    self._send_json(service.health())
                elif path == "/api/datasets":
                    self._send_json({"datasets": service.list_datasets()})
                elif path == "/api/batches":
                    ds = (q.get("dataset_id") or [None])[0]
                    limit = int((q.get("limit") or ["100"])[0])
                    self._send_json({"batches": service.list_batches(ds, limit)})
                elif path.startswith("/api/batches/"):
                    bid = path[len("/api/batches/"):].strip("/")
                    self._send_json(service.get_batch(bid))
                elif path == "/" or path == "/index.html":
                    self._send_html(STATIC_INDEX)
                else:
                    self._send_json({"error": "not found", "path": path}, 404)
            except ApiError as e:
                self._send_json({"error": e.message}, e.status)
            except Exception as e:  # noqa: BLE001
                self._send_json({"error": "internal: %s" % e}, 500)

        def do_POST(self):
            try:
                path = urlparse(self.path).path
                body = self._read_json()
                if path == "/api/datasets":
                    self._send_json(service.create_dataset(
                        body.get("values"), body.get("id"), body.get("name")), 201)
                else:
                    m_batch = re.match(r"^/api/datasets/([^/]+)/batches$", path)
                    m_stress = re.match(r"^/api/datasets/([^/]+)/stress$", path)
                    if m_batch:
                        self._send_json(service.create_batch(
                            m_batch.group(1), body.get("intervals")))
                    elif m_stress:
                        self._send_json(service.stress_batch(
                            m_stress.group(1),
                            int(body.get("k", 10000)), int(body.get("seed", 7))))
                    else:
                        self._send_json({"error": "not found", "path": path}, 404)
            except ApiError as e:
                self._send_json({"error": e.message}, e.status)
            except (TypeError, ValueError) as e:
                self._send_json({"error": "参数错误: %s" % e}, 400)
            except Exception as e:  # noqa: BLE001
                self._send_json({"error": "internal: %s" % e}, 500)

    return Handler


def build_server(db_path, host="127.0.0.1", port=0):
    service = RangeSumService(db_path)
    httpd = ThreadingHTTPServer((host, port), make_handler(service))
    return httpd, service


def main(argv=None):
    ap = argparse.ArgumentParser(description="区间和统计服务（p1_rs 前缀引擎 + SQLite）")
    ap.add_argument("--host", default=os.environ.get("RS_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("RS_PORT", "18097")))
    default_db = os.environ.get("RS_DB", os.path.join(ROOT, "build", "server", "rs_stats.db"))
    ap.add_argument("--db", default=default_db)
    args = ap.parse_args(argv)

    httpd, service = build_server(args.db, args.host, args.port)
    actual_port = httpd.server_address[1]
    print("rs-service listening on http://%s:%d  db=%s" % (args.host, actual_port, args.db),
          flush=True)
    print("demo dataset: demo-2000 (n=2000, (i*37)%%1000)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        service.close()


if __name__ == "__main__":
    main()
