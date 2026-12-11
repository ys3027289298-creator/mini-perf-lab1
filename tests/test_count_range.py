# -*- coding: utf-8 -*-
"""区间计数快内核的正确性测试。直接运行：python3 -I tests/test_count_range.py

用 Python 的逐个比较作为独立参考，逐项断言：

  1. 结果等于逐个比较数出来的个数（多规模 × 多分布 × 多区间）
  2. 全部落在区间内时结果等于总数
  3. 全部落在区间外时结果为零
  4. 区间只有一端（lo=INT_MIN / hi=INT_MAX）时结果也对
  5. 空数组、lo > hi 等退化情形
"""
import array
import os
import random
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import perf1  # noqa: E402

INT_MIN = -2 ** 31
INT_MAX = 2 ** 31 - 1


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("  ok:", msg)


def ref_count(seq, lo, hi):
    return sum(1 for v in seq if lo <= v <= hi)


def as_buffer(seq):
    b = array.array("i", seq)
    return b


def count_all(seq, lo, hi):
    """走 list 路径与原生缓冲路径，两者都必须等于参考值。"""
    got_list = perf1.count_in_range(seq, lo, hi)
    got_buf = perf1.count_in_range_buffer(as_buffer(seq), lo, hi)
    ref = ref_count(seq, lo, hi)
    return got_list, got_buf, ref


def main():
    rng = random.Random(20261212)
    print("kernel =", perf1.count_kernel())

    # 覆盖 SIMD 尾部与各条分块边界：不够 4/8/16/32/64 的长度、恰好的、多一个的
    sizes = [0, 1, 2, 3, 4, 5, 7, 8, 9, 15, 16, 17, 31, 32, 33, 63, 64, 65,
             127, 128, 129, 255, 256, 257, 1000, 2000, 4097]

    distributions = {
        "uniform-full": lambda n: [rng.randint(INT_MIN, INT_MAX) for _ in range(n)],
        "uniform-small": lambda n: [rng.randint(-300, 300) for _ in range(n)],
        "all-100": lambda n: [100] * n,
        "all-42": lambda n: [42] * n,
        "ascending": lambda n: list(range(-n // 2, n - n // 2)),
        "descending": lambda n: list(range(n - n // 2, -n // 2, -1)),
        "extremes": lambda n: [(INT_MIN if i % 2 else INT_MAX) for i in range(n)],
        "zero": lambda n: [0] * n,
    }

    # 每档配若干区间：命中全区间、全不命中、单端、正好卡边界、跨零
    def intervals(seq):
        ivs = [
            (100, 200), (-50, 50), (0, 0), (INT_MIN, INT_MAX),
            (INT_MIN, 0), (0, INT_MAX), (INT_MIN, INT_MIN), (INT_MAX, INT_MAX),
            (1, -1),  # lo > hi：应恒为 0
        ]
        if seq:
            lo_v, hi_v = min(seq), max(seq)
            ivs += [(lo_v, hi_v), (lo_v, lo_v), (hi_v, hi_v), (lo_v + 1, hi_v - 1)]
        return ivs

    print("[1] 结果等于逐个比较（%d 规模 × %d 分布 × 多区间）"
          % (len(sizes), len(distributions)))
    total = 0
    for dname, gen in distributions.items():
        for n in sizes:
            seq = gen(n)
            for lo, hi in intervals(seq):
                gl, gb, ref = count_all(seq, lo, hi)
                if not (gl == gb == ref):
                    raise AssertionError(
                        "%s n=%d [%d,%d]: list=%d buf=%d ref=%d"
                        % (dname, n, lo, hi, gl, gb, ref))
                total += 1
    check(True, "%d 组区间全部与逐个比较一致" % total)

    print("[2] 全部落在区间内 → 结果等于总数")
    for n in sizes:
        seq = [rng.randint(100, 200) for _ in range(n)]
        gl, gb, ref = count_all(seq, 100, 200)
        if not (gl == gb == n == ref):
            raise AssertionError("n=%d all-in: list=%d buf=%d ref=%d" % (n, gl, gb, ref))
    check(True, "全落区间内时结果 = n（含 n=0 → 0）")

    print("[3] 全部落在区间外 → 结果为零")
    for n in sizes:
        for seq in ([rng.randint(201, 10 ** 6) for _ in range(n)],
                    [rng.randint(INT_MIN, 99) for _ in range(n)]):
            gl, gb, ref = count_all(seq, 100, 200)
            if not (gl == gb == ref == 0):
                raise AssertionError("n=%d all-out: list=%d buf=%d ref=%d"
                                     % (n, gl, gb, ref))
    check(True, "全落区间外时结果 = 0（上方、下方各一组）")

    print("[4] 区间只有一端")
    for n in sizes:
        seq = [rng.randint(INT_MIN, INT_MAX) for _ in range(n)]
        g1, b1, r1 = count_all(seq, INT_MIN, 200)
        g2, b2, r2 = count_all(seq, 100, INT_MAX)
        g3, b3, r3 = count_all(seq, INT_MIN, INT_MAX)
        if not (g1 == b1 == r1 and g2 == b2 == r2 and g3 == b3 == r3):
            raise AssertionError("n=%d one-sided mismatch" % n)
        if not (r3 == n):
            raise AssertionError("n=%d 全整数域应等于 n" % n)
    check(True, "单端区间 [INT_MIN,hi] / [lo,INT_MAX] 与全域均正确")

    print("[5] 大数组（16M）与参考实现一致")
    n = 16_000_000
    buf = array.array("i")
    state = rng.getstate()
    buf.fromlist([rng.randint(INT_MIN, INT_MAX) for _ in range(n)])
    rng.setstate(state)
    ref = ref_count(buf, 100, 200)
    got_buf = perf1.count_in_range_buffer(buf, 100, 200)
    check(got_buf == ref, "16M 全域随机：buffer 路径 %d == 参考 %d" % (got_buf, ref))
    # 再取一个命中密集的区间，确保校验的是非零计数
    ref2 = ref_count(buf, 0, 2 ** 30)
    got2 = perf1.count_in_range_buffer(buf, 0, 2 ** 30)
    check(got2 == ref2 and got2 > n // 8,
          "16M 全域随机 [0,2^30)：buffer 路径 %d == 参考 %d（非零密集命中）"
          % (got2, ref2))

    print("\ntest_count_range 全部通过。")


if __name__ == "__main__":
    main()
