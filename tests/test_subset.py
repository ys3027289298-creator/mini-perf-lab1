# -*- coding: utf-8 -*-
"""p1_is_subset 验收（Python 侧）：两条路径都对纯 Python 参考逐例比对。

  - 零封送路径：array('i') 直接取地址进 C，4M 规模计时只含 C 本体；
  - 列表路径：本模块惯例的 list -> c_int 构造，再调同一条 C 入口。

参考实现 `ref_subset` 不排序、不做归并：对 a 的每个元素在 b 里找第一个
尚未被占用的同值位置，找不到即“不是”。这是多重集语义的直译，与 C 实现
的两指针思路无关。
"""
import array
import ctypes
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1

LIMIT_MS = 29.0
N = 4_000_000


def ref_subset(a, b):
    used = [False] * len(b)
    for v in a:
        for j, w in enumerate(b):
            if not used[j] and w == v:
                used[j] = True
                break
        else:
            return False
    return True


def best_ms(fn, reps=7):
    fn()                                          # 预热：首次缺页不计入
    best = float("inf")
    for _ in range(reps):
        t0 = time.perf_counter()
        r = fn()
        best = min(best, (time.perf_counter() - t0) * 1e3)
    return best, r


def main():
    fails = 0

    def check(cond, msg):
        nonlocal fails
        if cond:
            print(f"  PASS {msg}")
        else:
            print(f"  FAIL {msg}")
            fails += 1

    print("== 报障机制 ==")
    a, b = [1, 2, 2, 3], [1, 2, 3, 4]
    check(perf1.is_subset(a, b) is False,
          "a={1,2,2,3} b={1,2,3,4}：成员检查会判成是，多重集判定返回不是")

    print("== 五项判据 ==")
    check(perf1.is_subset([1, 2, 3, 4], [1, 2, 3, 5]) is False, "差一个元素（末尾）返回不是")
    check(perf1.is_subset([1, 2, 4, 5], [1, 2, 3, 5]) is False, "差一个元素（中间）返回不是")
    check(perf1.is_subset([1, 1, 2], [1, 2, 3]) is False, "差一个副本（重复值）返回不是")
    s = [-3, -1, 0, 0, 7, 42]
    check(perf1.is_subset(s, s) is True, "两条完全一样返回是")
    check(perf1.is_subset([], [1, 2, 3]) is True, "空序列返回是")
    check(perf1.is_subset([], []) is True, "两条都空返回是")
    check(perf1.is_subset([1, 2, 3, 4], [1, 2, 3]) is False, "第一长于第二返回不是")
    check(perf1.is_subset([1, 2, 3], [1, 2, 3, 4]) is True, "第一短于第二且是前缀返回是")
    check(perf1.is_subset([1, 2, 3], []) is False, "第二为空而第一非空返回不是")

    print("== 随机差分（含空序列与重复值） ==")
    rng = random.Random(20261212)
    rounds = 4000
    bad = 0
    for _ in range(rounds):
        na, nb = rng.randrange(0, 40), rng.randrange(0, 40)
        span = rng.randrange(1, 12)
        aa = sorted(rng.randrange(-5, span) for _ in range(na))
        bb = sorted(rng.randrange(-5, span) for _ in range(nb))
        if perf1.is_subset(aa, bb) != ref_subset(aa, bb):
            bad += 1
            if bad == 1:
                print(f"  首个不一致: a={aa} b={bb}")
    check(bad == 0, f"{rounds} 组随机与纯 Python 参考一致")

    print("== 四百万规模 ==")
    base = array.array("i", range(N))
    buf2 = array.array("i", range(N))

    ms, r = best_ms(lambda: perf1.is_subset(base, buf2))
    check(r is True, "完全一样返回是")
    check(ms <= LIMIT_MS, f"完全一样 {ms:.3f} ms (限 {LIMIT_MS:.0f})")

    buf2[N - 1] = N
    ms, r = best_ms(lambda: perf1.is_subset(base, buf2))
    check(r is False, "差一个元素（末尾）返回不是")
    check(ms <= LIMIT_MS, f"差一个元素（末尾） {ms:.3f} ms (限 {LIMIT_MS:.0f})")
    buf2[N - 1] = N - 1

    buf2[N // 2] = buf2[N // 2 - 1]
    ms, r = best_ms(lambda: perf1.is_subset(base, buf2))
    check(r is False, "差一个元素（中间，重复值）返回不是")
    check(ms <= LIMIT_MS, f"差一个元素（中间） {ms:.3f} ms (限 {LIMIT_MS:.0f})")
    buf2[N // 2] = N // 2

    short = array.array("i", range(N - 1))
    ms, r = best_ms(lambda: perf1.is_subset(base, short))
    check(r is False, "第一比第二长一个返回不是")
    check(ms <= LIMIT_MS, f"第一比第二长一个 {ms:.3f} ms (限 {LIMIT_MS:.0f})")

    empty = array.array("i")
    ms, r = best_ms(lambda: perf1.is_subset(empty, base))
    check(r is True and ms <= LIMIT_MS, "空序列返回是")

    evens = array.array("i", range(0, 2 * N, 2))
    whole = array.array("i", range(2 * N))
    ms, r = best_ms(lambda: perf1.is_subset(evens, whole))
    check(r is True, "偶数序列含于 0..2N-1")
    check(ms <= LIMIT_MS, f"偶数序列含于 0..2N-1 {ms:.3f} ms (限 {LIMIT_MS:.0f})")

    odds = array.array("i", range(1, 2 * N, 2))
    ms, r = best_ms(lambda: perf1.is_subset(odds, evens))
    check(r is False and ms <= LIMIT_MS, "完全不重叠返回不是")

    # 列表路径：整条 list 各封送一次再调用，结果必须与 array 路径一致
    lst = list(base)
    t0 = time.perf_counter()
    r = perf1.is_subset(lst, lst)
    list_ms = (time.perf_counter() - t0) * 1e3
    check(r is True, "列表路径结果一致")
    print(f"  列表路径（含两次封送） {list_ms:.1f} ms，仅作对照，不参与门禁")

    if fails:
        print(f"\n{fails} 项未通过")
        return 1
    print("\n全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
