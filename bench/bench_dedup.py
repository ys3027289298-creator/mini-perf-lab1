# -*- coding: utf-8 -*-
"""稳定去重基准：六百万元素，多分布，多轮取最小值；五项验收同屏 PASS/FAIL。"""
import os
import random
import sys
import time
import array

_ROOTS = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")]
sys.path.insert(0, os.path.join(_ROOTS[0], "python"))
import perf1  # noqa: E402

N = 6000000
REPS = 15
LIMIT_MS = 31.0


def ref_stable(seq):
    seen = set()
    out = []
    for v in seq:
        if v not in seen:
            seen.add(v)
            out.append(v)
    return out


def timer(fn, arg, reps=REPS):
    best = float("inf")
    last = None
    for _ in range(reps):
        t0 = time.perf_counter()
        last = fn(arg)
        dt = (time.perf_counter() - t0) * 1e3
        if dt < best:
            best = dt
    return best, last


def make(kind, n):
    random.seed(20261212 + kind)
    if kind == 0:
        return [random.getrandbits(31) - (1 << 30) for _ in range(n)]
    if kind == 1:
        return [random.randrange(1000) for _ in range(n)]
    if kind == 2:
        return [0] * n
    if kind == 3:
        return list(range(n))
    if kind == 4:
        a = list(range(n))
        if n > 1:
            a[n // 2] = a[n // 2 + 1]
        return a
    if kind == 5:
        return [42 if random.getrandbits(1) else random.getrandbits(31) - (1 << 30) for _ in range(n)]
    if kind == 6:
        return [(i % 16 if i < n // 2 else random.getrandbits(31) - (1 << 30)) for i in range(n)]
    raise ValueError(kind)


def main():
    names = ["全随机", "大量重复", "全部相同", "无重复", "一对重复", "一半相同", "开头集中重复"]
    print("n = %d，每档 %d 轮取最小值（Python 侧用 array('i') 零拷贝进 C），上限 %.0f ms" % (N, REPS, LIMIT_MS))
    all_ok = True
    worst = 0.0
    for kind, name in enumerate(names):
        seq = make(kind, N)
        buf = array.array("i", seq)
        out_buf = array.array("i", bytes(N * 4))
        # 直接对整块原生缓冲计时，避开 list 构造
        import ctypes
        ptr = ctypes.cast(buf.buffer_info()[0], perf1._I)
        optr = ctypes.cast(out_buf.buffer_info()[0], perf1._I)
        best = float("inf")
        m = 0
        for _ in range(REPS):
            t0 = time.perf_counter()
            m = perf1._LIB.p1_dedup_stable_fast(ptr, N, optr)
            dt = (time.perf_counter() - t0) * 1e3
            if dt < best:
                best = dt
        got = list(out_buf)[:m]

        ok = True
        # 1) 无重复
        if len(got) != len(set(got)):
            print("  [%s] 输出有重复" % name)
            ok = False
        # 2) 子序列
        want = ref_stable(seq)
        if got != want:
            print("  [%s] 与参考（保留首次出现）不一致" % name)
            ok = False
        # 3/4 专项
        if kind == 3 and (m != N or got != seq):
            print("  [无重复] 输出不等于输入")
            ok = False
        if kind == 2 and (m != 1 or got != [0]):
            print("  [全部相同] 未只留一个")
            ok = False
        if kind == 4 and m != N - 1:
            print("  [一对重复] 数量不对")
            ok = False
        within = best <= LIMIT_MS
        worst = max(worst, best)
        print("  %-12s m=%7d  最小 %6.2f ms  %s  %s" % (
            name, m, best, "达标" if within else "超时", "正确" if ok else "错误"))
        if not (ok and within):
            all_ok = False
    print("最慢一档 %.2f ms（上限 %.0f ms）" % (worst, LIMIT_MS))
    print("五项验收：PASS" if all_ok else "五项验收：FAIL")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
