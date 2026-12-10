"""第 K 小服务端：stdlib http.server + SQLite + 静态前端。

启动：
    make serve                 # 默认 127.0.0.1:8765
    python3 -m server.kth_server --port 9000
环境：HOST / PORT / PERF_LAB_DB / PERF_LAB_AUTOSEED=0

接口：
    GET  /                      前端页面 web/index.html
    GET  /app.js /styles.css    静态资源
    GET  /api/health            健康检查与算法标识
    GET  /api/records?limit=   基准表 kth_records（前端按接口看每批值）
    GET  /api/runs?limit=       批量请求记录 batch_runs
    GET  /api/metrics           验收/基准指标 bench_metrics
    POST /api/batches           跑一批（specs / batches+k / jobs 三种形态）
    POST /api/benchmark         现场跑 Python 口径基准并写库
"""
import argparse
import json
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from server import db, service, benchmark, seed  # noqa: E402

WEB_DIR = os.path.join(ROOT, "web")
MAX_BODY = 256 * 1024 * 1024
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".json": "application/json; charset=utf-8",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "KthLab/2.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("[kth-server] %s - %s\n" % (self.address_string(), fmt % args))

    # ---------- 基础响应 ----------
    def _send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_static(self, rel):
        # 防目录穿越：解析后必须仍在 WEB_DIR 内
        rel = rel.lstrip("/")
        if not rel:
            rel = "index.html"
        path = os.path.normpath(os.path.join(WEB_DIR, rel))
        if not path.startswith(os.path.abspath(WEB_DIR) + os.sep) and path != os.path.abspath(WEB_DIR):
            self._send_json({"error": "forbidden"}, 403)
            return
        if os.path.isdir(path):
            path = os.path.join(path, "index.html")
        if not os.path.isfile(path):
            self._send_json({"error": "not found", "path": rel}, 404)
            return
        ext = os.path.splitext(path)[1].lower()
        ctype = CONTENT_TYPES.get(ext, "application/octet-stream")
        try:
            with open(path, "rb") as f:
                body = f.read()
        except OSError:
            self._send_json({"error": "read failed"}, 500)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if ext in (".html", ".js", ".css"):
            self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        if length > MAX_BODY:
            raise ValueError("请求体过大（%d 字节）" % length)
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    # ---------- GET ----------
    def do_GET(self):
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)
            if path == "/api/health":
                import ctypes
                algo = "unknown"
                try:
                    lib = service.perf1._LIB
                    lib.p2_kth_algo_name.argtypes = []
                    lib.p2_kth_algo_name.restype = ctypes.c_char_p
                    algo = lib.p2_kth_algo_name().decode("utf-8")
                except Exception:
                    pass
                self._send_json({"ok": True, "algo": algo,
                                 "db": db.DB_PATH, "records": db.count_records(),
                                 "marshal": "batch = 1 native call + 2 bulk blocks"})
            elif path == "/api/records":
                limit = min(int(qs.get("limit", ["100"])[0]), 1000)
                run_id = qs.get("run_id", [None])[0]
                self._send_json({"records": db.recent_records(limit, int(run_id) if run_id else None)})
            elif path == "/api/runs":
                limit = min(int(qs.get("limit", ["20"])[0]), 200)
                self._send_json({"runs": db.recent_runs(limit)})
            elif path == "/api/metrics":
                self._send_json({"metrics": db.latest_metrics()})
            elif path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
            else:
                self._send_static(path)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._send_json({"error": "server error: %s" % e}, 500)

    # ---------- POST ----------
    def do_POST(self):
        try:
            parsed = urlparse(self.path)
            if parsed.path == "/api/batches":
                payload = self._read_json()
                jobs = service.normalize_request(payload)
                out = service.run_batch_request(
                    jobs, source=payload.get("source", "api"),
                    note=payload.get("note"))
                self._send_json({
                    "run_id": out["run_id"],
                    "engine": out["report"]["engine"],
                    "native_calls": out["report"]["native_calls"],
                    "marshal_blocks": out["report"]["marshal_blocks"],
                    "wall_ms": round(out["wall_ns"] / 1e6, 4),
                    "total_items": out["total_items"],
                    "results": out["results"],
                }, 201)
            elif parsed.path == "/api/benchmark":
                metrics, summary = benchmark.run_python_benchmark(save=True)
                self._send_json({"summary": summary, "metrics": db.latest_metrics()})
            else:
                self._send_json({"error": "not found"}, 404)
        except ValueError as e:
            self._send_json({"error": str(e)}, 400)
        except json.JSONDecodeError as e:
            self._send_json({"error": "JSON 解析失败: %s" % e}, 400)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._send_json({"error": "server error: %s" % e}, 500)


def autoseed():
    if os.environ.get("PERF_LAB_AUTOSEED", "1") == "0":
        return
    db.init_db()
    if db.count_records() == 0:
        print("[kth-server] 基准表为空，写入标准批次与验收指标 ...")
        try:
            # 启动播种只写标准批次 + 已有 C 门 JSON，不跑耗时的 Python 基准
            seed.seed_canonical(run_bench=False)
        except Exception:  # noqa: BLE001
            traceback.print_exc()


def main(argv=None):
    ap = argparse.ArgumentParser(description="第 K 小统计路径服务")
    ap.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8765")))
    args = ap.parse_args(argv)

    db.init_db()
    autoseed()
    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    print("[kth-server] 前端: http://%s:%d/  接口: /api/health" % (args.host, args.port))
    print("[kth-server] DB: %s" % db.DB_PATH)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[kth-server] 退出")
        httpd.shutdown()


if __name__ == "__main__":
    main()
