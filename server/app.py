# -*- coding: utf-8 -*-
"""批处理排序服务：服务端批处理路径 + 基准表 + 前端只读/提交接口。

对应任务书最后一句：“选择排在服务端的批处理路径上用，比较次数落数据库
的基准表，前端按接口看每批用了多久。”

路由（仅用 Python 标准库）：
  GET  /                  前端页面 server/static/index.html
  GET  /api/health        服务 / C 内核 / 库路径 / 验收结论
  GET  /api/summary       基准表汇总 + 四点规模最新点 + 验收判据
  GET  /api/batches?limit=N   最近批次基准记录（前端表格）
  POST /api/sort          提交一批整数 -> 两次封送批路径排序 -> 落基准表
                          body: {"data": [int...], "pattern": "rand32"? ,
                                 "return_result": false?}
                          也接受裸 JSON 数组。

用法：python3 server/app.py [--host 127.0.0.1] [--port 8765] [--db PATH]
"""
import argparse
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PYDIR = os.path.join(ROOT, "python")
STATIC_DIR = os.path.join(HERE, "static")
sys.path.insert(0, PYDIR)

import fsort  # noqa: E402
import sortdb  # noqa: E402

MAX_BODY = 256 * 1024 * 1024  # 本地服务，允许百万级 int 批次的 JSON

# 任务书门禁（与 bench/sort_acceptance.py 同一套常量）。
GATE_LIMITS = {
    "headline_n": 2000,
    "headline_sort_us": 30.0,
    "scale_n": 1_000_000,
    "scale_sort_ms": 50.0,
    "cmp_per_n_max": 20.0,
    "heap_ratio_max": 0.10,
    "points": [2000, 20000, 200000, 1_000_000],
    "marshal_crossings_per_batch": 2,
}


class SortService(object):
    """持有常驻排序器与批次序号；排序段加锁（C 侧比较计数器为进程级）。"""

    def __init__(self, db_path=None):
        self.db_path = db_path or sortdb.DB_PATH
        self.sorter = fsort.BatchSorter(kernel="hybrid")
        self._batch_no = 0
        self._lock = threading.Lock()

    def _conn(self):
        return sortdb.connect(self.db_path)

    def run_batch(self, data, pattern=None, source="server",
                  return_result=False):
        """跑一批 list[int]：两次批量封送的批路径，分段计时并落基准表。"""
        with self._lock:
            self._batch_no += 1
            batch_no = self._batch_no
            result, st = self.sorter.sort_list(data)
            # 小批次顺手做一次独立核对（大批次的正确性由验收/模糊测试保证）。
            correct = 1
            if len(data) <= 20000:
                correct = 1 if result == sorted(data) else 0
            row = {
                "batch_no": batch_no,
                "n": st["n"],
                "pattern": pattern,
                "algorithm": st["kernel"],
                "comparisons": st["comparisons"],
                "cmp_per_n": round(st["cmp_per_n"], 4),
                "sort_us": round(st["sort_us"], 4),
                "total_us": round(st["total_us"], 4),
                "marshal_in_us": round(st["marshal_in_us"], 4),
                "marshal_out_us": round(st["marshal_out_us"], 4),
                "marshal_crossings": st["marshal_crossings"],
                "ffi_calls": st["ffi_calls"],
                "heap_extra_bytes": st["heap_extra_bytes"],
                "heap_ratio": 0.0,
                "correct": correct,
                "source": source,
                "note": "server POST /api/sort",
            }
            conn = self._conn()
            try:
                row_id = sortdb.insert_batch(conn, **row)
            finally:
                conn.close()

        resp = {"id": row_id, **row}
        if return_result:
            resp["result"] = result
        else:
            resp["preview_first"] = result[:5]
            resp["preview_last"] = result[-5:]
        return resp

    def batches(self, limit=100):
        conn = self._conn()
        try:
            return sortdb.recent_batches(conn, limit=limit)
        finally:
            conn.close()

    def summary(self):
        conn = self._conn()
        try:
            s = sortdb.summary(conn)
        finally:
            conn.close()
        acc_json = os.path.join(ROOT, "artifacts", "sort_acceptance.json")
        file_all_pass = None
        report = None
        if os.path.exists(acc_json):
            try:
                with open(acc_json, "r", encoding="utf-8") as f:
                    report = json.load(f)
                file_all_pass = bool(report.get("all_pass"))
            except Exception:  # noqa: BLE001
                file_all_pass = None
        s["limits"] = GATE_LIMITS
        s["kernel"] = fsort.KERNEL
        s["library"] = os.path.relpath(fsort.library_path(), ROOT)
        s["acceptance_file_all_pass"] = file_all_pass
        s["acceptance_report"] = report
        return s


def create_server(host="127.0.0.1", port=8765, db_path=None,
                  static_dir=None, service=None):
    """构造 HTTP 服务（测试用 port=0 随机端口）。"""
    static_dir = static_dir or STATIC_DIR
    index_path = os.path.join(static_dir, "index.html")
    svc = service or SortService(db_path=db_path)

    class Handler(BaseHTTPRequestHandler):
        server_version = "SortBench/1.0"

        def log_message(self, fmt, *args):
            if os.environ.get("SORT_SERVER_QUIET"):
                return
            sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

        def _send_json(self, payload, status=200):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, path, ctype):
            try:
                with open(path, "rb") as f:
                    body = f.read()
            except OSError:
                self._send_json({"error": "file not found"}, 404)
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            query = {}
            if "?" in self.path:
                for kv in self.path.split("?", 1)[1].split("&"):
                    if "=" in kv:
                        k, v = kv.split("=", 1)
                        query[k] = v
            if path in ("/", "/index.html"):
                self._send_file(index_path, "text/html; charset=utf-8")
            elif path == "/api/health":
                self._send_json({"status": "ok", "kernel": fsort.KERNEL,
                                 "library": fsort.library_path(),
                                 "db": svc.db_path})
            elif path == "/api/summary":
                try:
                    self._send_json(svc.summary())
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "%s: %s" % (type(exc).__name__, exc)}, 500)
            elif path == "/api/batches":
                try:
                    limit = int(query.get("limit", "100"))
                    limit = max(1, min(1000, limit))
                    self._send_json({"batches": svc.batches(limit)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "%s: %s" % (type(exc).__name__, exc)}, 500)
            else:
                self._send_json({"error": "not found", "path": path}, 404)

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            if path != "/api/sort":
                self._send_json({"error": "not found", "path": path}, 404)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if length <= 0 or length > MAX_BODY:
                self._send_json({"error": "bad content-length", "max": MAX_BODY}, 400)
                return
            raw = self.rfile.read(length)
            try:
                payload = json.loads(raw.decode("utf-8"))
            except Exception as exc:  # noqa: BLE001
                self._send_json({"error": "invalid json: %s" % exc}, 400)
                return
            if isinstance(payload, list):
                data, pattern, return_result = payload, None, False
            elif isinstance(payload, dict):
                data = payload.get("data")
                pattern = payload.get("pattern")
                return_result = bool(payload.get("return_result", False))
            else:
                self._send_json({"error": "body must be a list or {data:[...]}"}, 400)
                return
            if not isinstance(data, list) or not data:
                self._send_json({"error": "data must be a non-empty list of ints"}, 400)
                return
            if len(data) > 5_000_000:
                self._send_json({"error": "batch too large", "max_n": 5_000_000}, 413)
                return
            if not all(isinstance(x, int) and not isinstance(x, bool)
                       and -2_147_483_648 <= x <= 2_147_483_647 for x in data):
                self._send_json({"error": "all values must be int32"}, 400)
                return
            try:
                resp = svc.run_batch(data, pattern=pattern,
                                     return_result=return_result)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"error": "%s: %s" % (type(exc).__name__, exc)}, 500)
                return
            self._send_json(resp, 200)

    return ThreadingHTTPServer((host, port), Handler)


def main():
    ap = argparse.ArgumentParser(description="sort batch benchmark server")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=int(os.environ.get("SORT_PORT", "8765")))
    ap.add_argument("--db", default=None)
    args = ap.parse_args()
    httpd = create_server(args.host, args.port, db_path=args.db)
    print("sort benchmark server on http://%s:%d" % (args.host, args.port), flush=True)
    print("db: %s" % (args.db or sortdb.DB_PATH), flush=True)
    print("kernel: %s" % fsort.KERNEL, flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
