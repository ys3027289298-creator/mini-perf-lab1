# -*- coding: utf-8 -*-
"""启动两段归并的批处理服务，前端打开 http://127.0.0.1:8000/ 查看每批条数与耗时。

用法：
  python3 -I bench/run_server.py             # 默认 127.0.0.1:8000
  python3 -I bench/run_server.py 0.0.0.0 8080
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

from benchmark_store import BenchmarkStore, DB_PATH
from server import MergeService, make_server


def main(argv):
    host = argv[1] if len(argv) > 1 else "127.0.0.1"
    port = int(argv[2]) if len(argv) > 2 else 8000
    store = BenchmarkStore(DB_PATH)
    svc = MergeService(store)
    httpd = make_server(store, host=host, port=port,
                        static_dir=os.path.join(_HERE))
    print("基准表：%s" % DB_PATH)
    print("服务已启动：http://%s:%d/  （/batches /stats /health）" % (host, port))
    print("参考：MergeService 常驻归并器已就绪，两段合计 %d 条以上自动并行"
          % svc.merger.PAR_MIN)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
