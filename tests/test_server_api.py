# -*- coding: utf-8 -*-
"""HTTP + SQLite 端到端测试：起真实 ThreadingHTTPServer（临时库、随机端口）。"""
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from server import db, service  # noqa: E402
from server.kth_server import Handler  # noqa: E402


class ServerApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="kthlab-test-")
        cls.dbpath = os.path.join(cls.tmp, "test_perf_lab.db")
        db.reset_connection()
        db.init_db(cls.dbpath)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        db.reset_connection()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _req(self, method, path, body=None):
        url = "http://127.0.0.1:%d%s" % (self.port, path)
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                return r.status, json.loads(raw.decode("utf-8")) if raw else {}
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw.decode("utf-8"))
            except Exception:
                return e.code, {"raw": raw.decode("utf-8", "replace")}

    def test_01_health_and_static(self):
        st, h = self._req("GET", "/api/health")
        self.assertEqual(st, 200)
        self.assertTrue(h["ok"])
        self.assertIn("radix", h["algo"])
        # 静态页面/资源走原始字节
        with urllib.request.urlopen("http://127.0.0.1:%d/" % self.port, timeout=10) as r:
            page = r.read().decode("utf-8")
        self.assertIn("第 K 小", page)
        with urllib.request.urlopen("http://127.0.0.1:%d/app.js" % self.port, timeout=10) as r:
            js = r.read().decode("utf-8")
        self.assertIn("renderBarChart", js)
        with urllib.request.urlopen("http://127.0.0.1:%d/styles.css" % self.port, timeout=10) as r:
            css = r.read().decode("utf-8")
        self.assertIn("--series-1", css)

    def test_02_post_specs_ladder_and_persist(self):
        specs = [{"n": n, "k": 10, "distribution": "classic"}
                 for n in (100, 2000, 20000)]
        st, resp = self._req("POST", "/api/batches", {"specs": specs, "source": "unittest"})
        self.assertEqual(st, 201, resp)
        self.assertEqual(len(resp["results"]), 3)
        self.assertEqual(resp["native_calls"], 1)
        self.assertEqual(resp["marshal_blocks"], 2)
        for sp, r in zip(specs, resp["results"]):
            data = service.generate_data(sp["n"], "classic")
            self.assertEqual(r["value"], sorted(data)[10])
            self.assertEqual(r["n"], sp["n"])
        # 落库：记录与 run 可经接口读到
        st, recs = self._req("GET", "/api/records?limit=10")
        self.assertEqual(st, 200)
        self.assertGreaterEqual(len(recs["records"]), 3)
        run_id = resp["run_id"]
        st, recs2 = self._req("GET", "/api/records?run_id=%d" % run_id)
        self.assertEqual(len(recs2["records"]), 3)
        st, runs = self._req("GET", "/api/runs")
        self.assertTrue(any(r["id"] == run_id for r in runs["runs"]))

    def test_03_post_batches_uniform_k(self):
        data = [(i * 37) % 1000 for i in range(2000)]
        st, resp = self._req("POST", "/api/batches",
                             {"k": 10, "batches": [data, [42] * 50],
                              "distribution": "classic"})
        self.assertEqual(st, 201, resp)
        self.assertEqual([r["value"] for r in resp["results"]], [5, 42])

    def test_04_validation_errors(self):
        st, resp = self._req("POST", "/api/batches",
                             {"specs": [{"n": 10, "k": 99, "distribution": "classic"}]})
        self.assertEqual(st, 400)
        self.assertIn("越界", resp["error"])
        st, resp = self._req("POST", "/api/batches", {"specs": []})
        self.assertEqual(st, 400)
        st, resp = self._req("POST", "/api/batches", {"nope": True})
        self.assertEqual(st, 400)
        st, resp = self._req("POST", "/api/batches",
                             {"jobs": [{"data": [1, 2], "k": 5}]})
        self.assertEqual(st, 400)

    def test_05_benchmark_endpoint_writes_metrics(self):
        st, resp = self._req("POST", "/api/benchmark", {})
        self.assertEqual(st, 200, resp)
        self.assertTrue(resp["summary"]["correctness_ok"], resp["summary"].get("failures"))
        # 绑定口径下新路径相对冒泡基线仍有数百倍优势（500x 硬门的权威口径是 make accept）
        self.assertGreaterEqual(resp["summary"]["speedup_x"], 200)
        st, metrics = self._req("GET", "/api/metrics")
        names = {m["metric"] for m in metrics["metrics"]}
        self.assertIn("py_speedup_vs_bubble_x", names)
        self.assertIn("py_n2000_k10_call_us", names)
        # 延迟门有明确判定；加速比诊断行允许 NULL（INFO）
        for m in metrics["metrics"]:
            if m["metric"].startswith("py_n"):
                self.assertIn(m["passed"], (0, 1))


if __name__ == "__main__":
    unittest.main(verbosity=2)
