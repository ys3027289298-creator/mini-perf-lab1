# -*- coding: utf-8 -*-
"""启动排序批处理基准服务（Makefile serve 的入口）。

等价于：python3 -I python/server.py --host 127.0.0.1 --port 8000
可选参数透传，例如：python3 -I bench/run_sort_server.py --port 8010
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))

import server  # noqa: E402

if __name__ == "__main__":
    sys.argv[0] = os.path.join(_ROOT, "python", "server.py")
    server.main()
