# -*- coding: utf-8 -*-
"""稳定去重的 Python 验收：多规模 × 多分布，与“保留首次出现”的参考实现逐项对拍。

五项要求：
  1) 去完之后没有重复；
  2) 留下的顺序与原来一致；
  3) 没有重复时输出等于输入；
  4) 全部相同时只留一个；
  5) 六百万元素 <= 31 ms（见 bench/bench_dedup.py 的多轮最小值）。
"""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1  # noqa: E402


def ref_stable(seq):
    seen = set()
    out = []
    for v in seq:
        if v not in seen:
            seen.add(v)
            out.append(v)
    return out


def check(seq, tag):
    got = perf1.dedup_stable(seq)
    want = ref_stable(seq)
    ok = True
    if got != want:
        print("  %s: 与参考不一致" % tag)
        ok = False
    if len(got) != len(set(got)):
        print("  %s: 输出有重复" % tag)
        ok = False
    # 子序列
    p = 0
    for v in seq:
        if p < len(got) and got[p] == v:
            p += 1
    if p != len(got):
        print("  %s: 输出不是输入的子序列" % tag)
        ok = False
    # ctypes 批量路径
    import array
    buf = array.array("i", got)
    out_buf = array.array("i", bytes(len(seq) * 4))
    m = perf1.dedup_stable_buffer(array.array("i", seq), out_buf)
    if list(out_buf)[:m] != want:
        print("  %s: 批量缓冲路径不一致" % tag)
        ok = False
    return ok


def main():
    random.seed(20261212)
    sizes = [0, 1, 2, 3, 5, 7, 8, 15, 16, 31, 63, 64, 65, 100, 1000, 70000, 300000]
    fails = 0
    cases = 0
    for n in sizes:
        seqs = {
            "全随机": [random.getrandbits(31) - (1 << 30) for _ in range(n)],
            "大量重复": [random.randrange(7) for _ in range(n)],
            "全部相同": [0] * n,
            "无重复": list(range(n)),
            "一对重复": (list(range(n))[: n // 2] + [n // 2] + list(range(n // 2 + 1, n))) if n >= 2 else list(range(n)),
            "开头集中重复": [i % 3 if i < n // 3 else random.getrandbits(31) for i in range(n)],
        }
        for tag, seq in seqs.items():
            if not check(seq, "n=%d %s" % (n, tag)):
                fails += 1
            cases += 1
    print("dedup Python 正确性：%d 组，失败 %d" % (cases, fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
