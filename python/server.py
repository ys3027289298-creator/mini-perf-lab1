# -*- coding: utf-8 -*-
"""服务端批处理：两段归并跑在服务端的批处理路径上，耗时落数据库基准表，
前端通过 HTTP 接口按批次查看每批并了多少条、花了多久。

三层各自可单独使用：
  BenchmarkStore —— 基准表读写（sqlite，标准库），见 benchmark_store.py
  MergeService   —— 持有常驻 BatchMerger，归并并计时、落库
  make_server    —— http.server 只读接口 + 前端页面（GET /batches、GET /stats）
"""
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from benchmark_store import BenchmarkStore, DB_PATH
from merge_batch import BatchMerger

__all__ = ["BenchmarkStore", "MergeService", "make_server", "DB_PATH"]


class MergeService(object):
    """常驻归并服务：每批两段数据归并、分段计时，并把耗时与条数写入基准表。"""

    def __init__(self, store, initial=0, workers=None):
        self.store = store
        self.merger = BatchMerger(initial=initial, workers=workers)
        self._batch_no = 0

    def run_batch(self, a, b):
        """跑一批：装缓冲（封送 1）-> C 归并 -> 取结果（封送 2），分段计时并落库。

        a、b 可以是 list 或 array('i')。返回 dict：结果 + 各段耗时 + 表行 id。
        """
        self._batch_no += 1
        t0 = time.perf_counter_ns()
        self.merger.load(a, b)                 # 封送 1：两段整批进原生缓冲
        t1 = time.perf_counter_ns()
        n = self.merger.merge()                # C 侧归并（大输入走并行切段）
        t2 = time.perf_counter_ns()
        result = self.merger.to_list()         # 封送 2：结果整批取回
        t3 = time.perf_counter_ns()

        marshal_in_us = (t1 - t0) / 1000.0
        elapsed_us = (t2 - t1) / 1000.0
        marshal_out_us = (t3 - t2) / 1000.0

        row_id = self.store.record(
            self._batch_no, len(a), len(b), elapsed_us,
            marshal_in_us, marshal_out_us,
        )
        return {
            "id": row_id,
            "batch_no": self._batch_no,
            "n_a": len(a),
            "n_b": len(b),
            "n": n,
            "elapsed_us": elapsed_us,
            "marshal_in_us": marshal_in_us,
            "marshal_out_us": marshal_out_us,
            "result": result,
        }

    def run_arrays(self, a, b):
        """主路径：入站数据已是 array('i')，直接进 C，结果留在常驻缓冲。

        需要结果对象时再调 merger.result_list()；基准表按两段条数记录。
        """
        self._batch_no += 1
        t0 = time.perf_counter_ns()
        n = self.merger.merge_arrays(a, b)
        t1 = time.perf_counter_ns()
        elapsed_us = (t1 - t0) / 1000.0
        row_id = self.store.record(self._batch_no, len(a), len(b), elapsed_us, 0.0, 0.0)
        return {
            "id": row_id,
            "batch_no": self._batch_no,
            "n_a": len(a),
            "n_b": len(b),
            "n": n,
            "elapsed_us": elapsed_us,
            "marshal_in_us": 0.0,
            "marshal_out_us": 0.0,
        }


def make_server(store, host="127.0.0.1", port=8000, static_dir=None):
    """构造只读 HTTP 服务：前端按接口查看每批并了多少条、耗时多少。"""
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
            elif path == "/batches":
                limit = 50
                if "?" in self.path:
                    for kv in self.path.split("?", 1)[1].split("&"):
                        if kv.startswith("limit="):
                            try:
                                limit = max(1, min(1000, int(kv.split("=", 1)[1])))
                            except ValueError:
                                pass
                self._send({"batches": store.recent(limit)})
            elif path == "/stats":
                self._send(store.stats())
            else:
                self._send({"error": "not found"}, 404)

        def log_message(self, fmt, *args):
            pass

    return ThreadingHTTPServer((host, port), Handler)
