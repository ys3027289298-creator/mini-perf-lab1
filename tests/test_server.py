# -*- coding: utf-8 -*-
"""server/app.py 的 HTTP 契约测试：随机端口起真服务，打全部关键路由。

运行：python3 -I -m unittest discover -s tests -p 'test_server.py'
"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))
sys.path.insert(0, os.path.join(_ROOT, "server"))

os.environ.setdefault("SORT_SERVER_QUIET", "1")

import app as server_app  # noqa: E402


class ServerTestBase(unittest.TestCase):
    httpd = None
    thread = None
    base = None
    tmpdb = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        cls.tmp.close()
        cls.tmpdb = cls.tmp.name
        cls.httpd = server_app.create_server("127.0.0.1", 0, db_path=cls.tmpdb)
        port = cls.httpd.server_address[1]
        cls.base = "http://127.0.0.1:%d" % port
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        if cls.httpd is not None:
            cls.httpd.shutdown()
            cls.httpd.server_close()
        if cls.thread is not None:
            cls.thread.join(timeout=5)
        if cls.tmpdb and os.path.exists(cls.tmpdb):
            os.unlink(cls.tmpdb)

    def get(self, path, raw=False):
        req = urllib.request.Request(self.base + path)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                body = resp.read()
                status = resp.status
        except urllib.error.HTTPError as e:
            body = e.read()
            status = e.code
        return (status, body) if raw else (status, json.loads(body.decode("utf-8")))

    def post_json(self, path, obj):
        data = json.dumps(obj).encode("utf-8")
        req = urllib.request.Request(
            self.base + path, data=data, method="POST",
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))


class TestServerRoutes(ServerTestBase):
    def test_01_index_html(self):
        status, body = self.get("/", raw=True)
        self.assertEqual(status, 200)
        text = body.decode("utf-8")
        self.assertIn("批处理排序基准台", text)
        self.assertIn("/api/sort", text)

    def test_02_health(self):
        status, j = self.get("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(j["status"], "ok")
        self.assertIn("fsort-hybrid", j["kernel"])
        self.assertTrue(os.path.exists(j["library"]))

    def test_03_summary_contract(self):
        status, j = self.get("/api/summary")
        self.assertEqual(status, 200)
        self.assertEqual(j["limits"]["points"], [2000, 20000, 200000, 1000000])
        self.assertEqual(j["limits"]["headline_sort_us"], 30.0)
        self.assertEqual(j["limits"]["scale_sort_ms"], 50.0)
        self.assertEqual(j["limits"]["cmp_per_n_max"], 20.0)

    def test_04_batches_empty(self):
        status, j = self.get("/api/batches?limit=50")
        self.assertEqual(status, 200)
        self.assertIsInstance(j["batches"], list)

    def test_05_post_sort_small(self):
        data = [3, 1, 2, -5, 0, 7, 7, -2147483648, 2147483647]
        status, j = self.post_json("/api/sort", {"data": data, "return_result": True})
        self.assertEqual(status, 200, j)
        self.assertEqual(j["result"], sorted(data))
        self.assertEqual(j["n"], len(data))
        self.assertEqual(j["marshal_crossings"], 2)
        self.assertEqual(j["ffi_calls"], 1)
        self.assertEqual(j["correct"], 1)
        self.assertGreaterEqual(j["comparisons"], 0)
        self.assertGreater(j["sort_us"], 0.0)
        # 落库后可从接口读回
        status, j2 = self.get("/api/batches?limit=10")
        self.assertEqual(status, 200)
        ids = [r["id"] for r in j2["batches"]]
        self.assertIn(j["id"], ids)
        row = next(r for r in j2["batches"] if r["id"] == j["id"])
        self.assertEqual(row["comparisons"], j["comparisons"])
        self.assertEqual(row["source"], "server")

    def test_06_post_sort_2k_canonical(self):
        data = [(i * 37) % 1000 for i in range(2000)]
        status, j = self.post_json("/api/sort",
                                   {"data": data, "pattern": "mod37",
                                    "return_result": False})
        self.assertEqual(status, 200, j)
        self.assertEqual(j["correct"], 1)  # n<=20000 服务端独立核对
        self.assertEqual(j["marshal_crossings"], 2)
        self.assertLess(j["cmp_per_n"], 20.0)
        self.assertIn("preview_first", j)
        self.assertEqual(j["preview_first"], sorted(data)[:5])

    def test_07_post_validation(self):
        status, j = self.post_json("/api/sort", {"data": [1, "x", 2]})
        self.assertEqual(status, 400)
        self.assertIn("int32", j["error"])
        status, j = self.post_json("/api/sort", {"data": []})
        self.assertEqual(status, 400)
        status, j = self.post_json("/api/sort", {"foo": 1})
        self.assertEqual(status, 400)

    def test_08_404(self):
        status, _ = self.get("/no-such-route")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
