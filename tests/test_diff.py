# -*- coding: utf-8 -*-
"""p1_diff_sorted 五项验收（Python 侧）：与纯 Python 集合参考对拍。"""
import array
import ctypes
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1


def ref_diff(a, b):
    """独立参考：集合语义，升序去重。"""
    return sorted(set(a) - set(b))


def main():
    fails = 0

    def expect(tag, got, want):
        nonlocal fails
        if got != want:
            print(f"[FAIL] {tag}: got={got[:10]} want={want[:10]}")
            fails += 1

    # 规则 1 + 重复回归：采样里看到的“重叠七成、输出翻倍”场景
    a = [1, 1, 2, 2, 3, 3, 4, 4, 5, 5]
    b = [1, 2, 3]
    expect("重复输入集合语义", perf1.diff_sorted(a, b), [4, 5])
    naive = perf1.diff_sorted_naive(a, b)
    assert len(naive) == 7 and len(set(naive)) < len(naive), "朴素基线应保留重复"
    print(f"[ok] 朴素多重集基线仍含重复（{len(naive)} 个），快内核已去重")

    # 规则 2：完全一样 -> 空
    s = [1, 1, 2, 3, 3, 3]
    expect("完全相同 -> 空", perf1.diff_sorted(s, s), [])

    # 规则 3：完全不重叠 -> 等于 a 的不同值
    x, y = [1, 1, 3, 5, 5, 7], [2, 4, 6, 8]
    expect("完全不重叠", perf1.diff_sorted(x, y), [1, 3, 5, 7])

    # 规则 4：一侧为空
    expect("b 为空", perf1.diff_sorted(x, []), [1, 3, 5, 7])
    expect("a 为空", perf1.diff_sorted([], y), [])
    expect("双空", perf1.diff_sorted([], []), [])

    # 随机对拍：小值域逼出重复，含空序列
    rng = random.Random(20261212)
    rounds = 2000
    for r in range(rounds):
        na, nb = rng.randrange(0, 300), rng.randrange(0, 300)
        span = rng.randrange(1, 25)
        aa = sorted(rng.randrange(-10, span) for _ in range(na))
        bb = sorted(rng.randrange(-10, span) for _ in range(nb))
        expect(f"fuzz{r}", perf1.diff_sorted(aa, bb), ref_diff(aa, bb))
    print(f"[ok] {rounds} 组随机对拍与纯 Python 参考一致")

    # 零拷贝 array 路径
    ca, cb = array.array("i", x), array.array("i", y)
    out, n = perf1.diff_sorted_buffer(ca, cb)
    expect("array 零拷贝路径", list(out)[:n], [1, 3, 5, 7])

    # 规则 5：9M × 2，warm 计时 <= 43ms
    N = 9_000_000
    ca = array.array("i", (i * 2 for i in range(N)))
    cb = array.array("i", (i * 2 + 1 for i in range(N)))
    buf = (ctypes.c_int * (2 * N))()
    _, n = perf1.diff_sorted_buffer(ca, cb, out=buf)  # 预热，吃掉首次缺页
    assert n == N
    best = float("inf")
    for _ in range(7):
        t0 = time.perf_counter()
        out, n = perf1.diff_sorted_buffer(ca, cb, out=buf)
        dt = (time.perf_counter() - t0) * 1e3
        best = min(best, dt)
    ok_time = best <= 43.0
    print(f"9M 不重叠: warm 最佳 {best:.2f} ms，输出 {n}，规则5 {'PASS' if ok_time else 'FAIL'}")
    if not ok_time:
        fails += 1

    # 七成重叠：输出无重复，条数 = 30% N
    ca = array.array("i", range(N))
    shared = N * 7 // 10
    cb = array.array("i", list(range(shared)) + [i + N for i in range(shared, N)])
    out, n = perf1.diff_sorted_buffer(ca, cb, out=buf)
    vals = list(out)[:n]
    if n != N - shared or len(set(vals)) != n:
        print(f"[FAIL] 七成重叠: n={n} 有重复={len(set(vals)) != n}")
        fails += 1
    else:
        print(f"[ok] 七成重叠: 输出 {n} 条且无重复（朴素基线会翻倍）")

    print("fails=%d" % fails)
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
