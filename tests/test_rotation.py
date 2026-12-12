# -*- coding: utf-8 -*-
"""p1_find_rotation 五项验收：
1) 返回位置上确实是最小值
2) 没转报 0
3) 转 n-1 位报 n-1
4) 序列有重复值时结果仍正确
5) 找一次 ≤ 9ns（题面规模 n=64，C 层计时；此处做功能与计时旁证）
另与线性扫描基线对拍。
"""
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1


def rotated(base, k):
    n = len(base)
    k %= n
    return base[n - k:] + base[:n]


def main():
    fails = 0

    # 1) 报出来的位置上确实是最小值：无重复 16 元素穷举所有旋转位
    base = list(range(16))
    for k in range(16):
        a = rotated(base, k)
        got = perf1.find_rotation(a)
        if a[got] != min(a):
            print(f"[1] FAIL k={k}: 返回 {got}，该位置不是最小值")
            fails += 1
    # 题面陷阱：转 1 位、转 7 位都必须报对；半圈不能报成 0
    for k in (1, 7, 8):
        got = perf1.find_rotation(rotated(base, k))
        if got != k:
            print(f"[1] FAIL 转 {k} 位报 {got}")
            fails += 1
    print("[1] 报数即最小值（含转1/转7/半圈）:", "PASS" if fails == 0 else "FAIL")

    # 2) 没转报 0
    r2 = perf1.find_rotation(base)
    ok2 = r2 == 0
    fails += not ok2
    print(f"[2] 没转报 0: {'PASS' if ok2 else 'FAIL'} (got={r2})")

    # 3) 转 n-1 位报 n-1
    r3 = perf1.find_rotation(rotated(base, 15))
    ok3 = r3 == 15
    fails += not ok3
    print(f"[3] 转 n-1 报 n-1: {'PASS' if ok3 else 'FAIL'} (got={r3})")

    # 4) 重复值：多组非降序列穷举旋转，与基线对拍；答案要求落在最小值位
    ok4 = True
    dup_bases = [
        [1, 1, 2, 3, 5, 8, 13, 13],
        [1, 1, 1, 2, 3, 3],
        [5] * 10,
        [1, 2, 2, 3, 4, 5, 5, 6, 7],
    ]
    for b in dup_bases:
        for k in range(len(b)):
            a = rotated(b, k)
            got = perf1.find_rotation(a)
            if a[got] != min(a):
                ok4 = False
                print(f"[4] FAIL base={b} k={k} got={got}")
    # 首尾同最小值的陷阱
    for a in ([1, 2, 3, 1], [1, 1, 2, 4, 1, 1]):
        got = perf1.find_rotation(a)
        if a[got] != min(a):
            ok4 = False
            print(f"[4] FAIL trap {a} got={got}")
    # 随机对拍 2000 组
    random.seed(20261212)
    for _ in range(2000):
        n = random.randint(1, 150)
        b, v = [], 0
        for _ in range(n):
            v += random.randrange(4)
            b.append(v)
        k = random.randrange(n)
        a = rotated(b, k)
        got, naive = perf1.find_rotation(a), perf1.find_rotation_naive(a)
        if a[got] != min(a) or (len(set(a)) == n and got != naive):
            ok4 = False
            print(f"[4] FAIL 随机对拍 n={n} k={k} fast={got} naive={naive}")
            break
    fails += not ok4
    print("[4] 重复值正确 + 2000 组随机对拍:", "PASS" if ok4 else "FAIL")

    # 5) 计时旁证：n=64，多轮取最好值（含 ctypes 封送；纯 C 计时见 bench/rotation_bench.c）
    n = 64
    a = rotated(list(range(n)), n // 3)
    best = float("inf")
    for _ in range(9):
        t0 = time.perf_counter_ns()
        for _ in range(100000):
            perf1.find_rotation(a)
        best = min(best, (time.perf_counter_ns() - t0) / 100000)
    print(f"[5] n=64 单次耗时（含 ctypes 封送）最好值 {best:.1f} ns；"
          "纯 C 内核 ≤9ns 以 make bench-rotation 为准")

    print("\n五项功能验收:", "ALL PASS" if fails == 0 else f"fails={fails}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
