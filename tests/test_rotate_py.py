# -*- coding: utf-8 -*-
"""旋转绑定的 Python 侧正确性与边界测试（可直接运行，失败时退出码非 0）。

覆盖：
  * 三种 C 内核（fast/cycle/reverse）+ list/buffer/copy 三条路径，
    对拍直接公式 expected[i] = src[(i+k) mod n] 与纯 Python 逐位搬移；
  * k=0（转零位）、k=n 与倍数圈（转整圈回到原样）、k>n、n=0/1；
  * 10 万条量级整圈恒等（验收第 11 条）；
  * 重复旋转的复合性（转 k 两次 == 转 2k mod n）；
  * 每次 API 调用恰好进入一次 C 内核。
"""
import array
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import rotate_lab as rl  # noqa: E402

fails = 0
checks = 0


def check(cond, msg):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("  FAIL: " + msg)


def exhaustive_small():
    print("[1] 小规模穷举对拍（n=0..24，k=0..2n+2，三种算法）")
    for n in range(0, 25):
        base = [(i * 37) % 1000 - 500 for i in range(n)]
        for k in range(0, 2 * n + 3):
            want = rl.expected_left(base, k)
            want_naive = rl.naive_rotate_left_copy(base, k)
            check(want == want_naive, "公式与逐位搬移不一致 n=%d k=%d" % (n, k))
            for algo in rl.ALGOS:
                eng = rl.RotateEngine(algo)
                got_list = eng.rotate_list(base, k)
                check(got_list == want,
                      "%s list 路径错误 n=%d k=%d" % (algo, n, k))
                buf = array.array("i", base)
                ret = eng.rotate_buffer(buf, k)
                kn = (k % n) if n else 0
                check(ret == kn, "%s 返回规范化 k 错误" % algo)
                check(list(buf) == want,
                      "%s buffer 路径错误 n=%d k=%d" % (algo, n, k))
                got_copy = eng.rotate_copy(base, k)
                check(got_copy == want, "%s copy 路径错误 n=%d k=%d" % (algo, n, k))
            # 入参不被 list 路径修改
            check(base == [(i * 37) % 1000 - 500 for i in range(n)],
                  "rotate_list 修改了入参 n=%d" % n)


def edge_cases():
    print("[2] 边界：k=0 / 整圈 / 超圈 / n=0,1 / 负向数据")
    cases = [
        ([], 5, []),
        ([42], 0, [42]), ([42], 1, [42]), ([42], 999, [42]),
        ([1, 2, 3, 4, 5], 0, [1, 2, 3, 4, 5]),
        ([1, 2, 3, 4, 5], 5, [1, 2, 3, 4, 5]),       # 整圈
        ([1, 2, 3, 4, 5], 10, [1, 2, 3, 4, 5]),      # 两整圈
        ([1, 2, 3, 4, 5], 7, [3, 4, 5, 1, 2]),       # 一圈加 2
        ([-5, -1, 0, 7, 99], 3, [7, 99, -5, -1, 0]),
    ]
    for seq, k, want in cases:
        for algo in rl.ALGOS:
            got = rl.RotateEngine(algo).rotate_list(seq, k)
            check(got == want, "%s 边界错误 seq=%s k=%d got=%s" % (algo, seq, k, got))
        buf = array.array("i", seq)
        rl.RotateEngine("fast").rotate_buffer(buf, k)
        check(list(buf) == want, "buffer 边界错误 seq=%s k=%d" % (seq, k))
    # k=0 时缓冲内容逐位置不变（不是“转一圈再转回”的巧合，而是提前返回）
    a = array.array("i", [10, 20, 30, 40])
    rl.RotateEngine("fast").rotate_buffer(a, 0)
    check(list(a) == [10, 20, 30, 40], "k=0 改变了位置")


def full_circle_100k():
    print("[3] 十万条量级整圈回到原样（验收第 11 条）")
    n = 100_000
    base = array.array("i", [(i * 37) % 100000 for i in range(n)])
    for algo in rl.ALGOS:
        buf = array.array("i", base)
        eng = rl.RotateEngine(algo)
        ret = eng.rotate_buffer(buf, n)          # 整圈
        check(ret == 0 and buf == base, "%s 100k 整圈未回到原样" % algo)
        buf = array.array("i", base)
        eng.rotate_buffer(buf, 3 * n + 7)        # 三整圈 + 7
        # 核对边界位置（结果应等于左移 7 位）：buf[0]=base[7]，buf[-1]=base[6]
        check(buf[0] == base[7] and buf[1] == base[8] and
              buf[n - 1] == base[6], "%s 100k 超圈移位错误" % algo)


def composition():
    print("[4] 复合性：连续转 k1、k2 == 一次转 (k1+k2) mod n")
    for n in (7, 100, 2000):
        base = [(i * 13 + 5) % 997 for i in range(n)]
        e = rl.RotateEngine("fast")
        a = e.rotate_list(base, 3)
        a = e.rotate_list(a, 4)
        want = rl.expected_left(base, 7)
        check(a == want, "复合旋转不一致 n=%d" % n)


def call_count():
    print("[5] 每批恰好一次 C 内核入口")
    eng = rl.RotateEngine("fast")
    orig = eng._fn
    calls = {"n": 0}

    def counting(ptr, n, k):
        calls["n"] += 1
        return orig(ptr, n, k)

    eng._fn = counting
    buf = array.array("i", [1, 2, 3, 4, 5])
    eng.rotate_buffer(buf, 2)
    check(calls["n"] == 1, "rotate_buffer C 调用次数=%d" % calls["n"])
    eng.rotate_list([1, 2, 3, 4, 5], 2)
    check(calls["n"] == 2, "rotate_list C 调用次数累计=%d" % calls["n"])


def wrong_type():
    print("[6] 错误类型与空库行为")
    try:
        rl.RotateEngine().rotate_buffer([1, 2, 3], 1)
        check(False, "list 传给 rotate_buffer 应抛 TypeError")
    except TypeError:
        check(True, "list 传给 rotate_buffer 抛 TypeError")
    check(rl.rotate_left([], 5) == [], "空 list 返回空")


def main():
    print("rotate_lab 引擎标识:", rl.ENGINE_ID)
    exhaustive_small()
    edge_cases()
    full_circle_100k()
    composition()
    call_count()
    wrong_type()
    print("\ntest_rotate_py: %d 项检查，%d 失败" % (checks, fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
