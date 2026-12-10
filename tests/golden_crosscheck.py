# -*- coding: utf-8 -*-
"""跨进程金向量驱动：在全新解释器里经 ctypes 调用编译好的 libperf1.so，
打印指定 (n, seed) 对恒等序列 0..n-1 的洗牌结果。

用法：python3 -I tests/golden_crosscheck.py <n> <seed（支持 0x 十六进制）>
被 tests/test_shuffle.py 的跨进程用例调用，也可人工在另一台机器上与
tests/shuffle_golden.json 对拍，验证“换机器结果同一套”。
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import perf1  # noqa: E402


def main(argv):
    n = int(argv[1])
    seed = int(argv[2], 0)
    out = perf1.shuffle(list(range(n)), seed)
    sys.stdout.write(" ".join(str(x) for x in out) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
