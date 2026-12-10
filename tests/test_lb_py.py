# -*- coding: utf-8 -*-
"""Perf Lab 2 Python 绑定的正确性与语义测试。直接运行：python3 -I tests/test_lb_py.py"""
import array
import bisect
import os
import random
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import lbfast  # noqa: E402


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("  ok:", msg)


def linear_lb(a, key):
    for i, v in enumerate(a):
        if v >= key:
            return i
    return len(a)


def main():
    rng = random.Random(20261211)

    distributions = {
        "strict": lambda n: list(range(n)),
        "strict-offset": lambda n: [v - n // 2 for v in range(n)],
        "narrow-dup": lambda n: sorted(rng.randrange(-3, 4) for _ in range(n)),
        "full-rand": lambda n: sorted(rng.randint(-2 ** 31, 2 ** 31 - 1) for _ in range(n)),
        "equal": lambda n: [42] * n,
        "mod37": lambda n: sorted((i * 37) % 1000 for i in range(n)),
        "runs": lambda n: [(i // 16) * 10 for i in range(n)],
        "extremes": lambda n: sorted([(-2 ** 31) if i % 2 else (2 ** 31 - 1) for i in range(n)]),
    }
    sizes = [0, 1, 2, 3, 31, 32, 33, 63, 64, 65, 127, 128, 129, 257, 1000, 2000, 20000]

    print("[1] 批量接口与 bisect / 逐个比较完全一致（8 分布 × 多规模）")
    total_cases = 0
    for dname, gen in distributions.items():
        for n in sizes:
            data = gen(n)
            idx = lbfast.LowerBoundIndex(data)
            # 每档取一组确定性 key：边界 + 表内抽样 + 随机
            keys = [-2 ** 31, 2 ** 31 - 1, -10 ** 9, 10 ** 9]
            if n:
                keys += [data[0], data[-1], data[n // 2]]
                keys += [data[min(n - 1, p)] for p in (n // 4, 3 * n // 4)]
            keys += [rng.randint(-2 ** 31, 2 ** 31 - 1) for _ in range(50)]
            got = idx.batch(keys)
            ref_bs = [bisect.bisect_left(data, k) for k in keys]
            check(got == ref_bs, "%s n=%d batch == bisect_left（%d key）"
                  % (dname, n, len(keys)))
            # 字面逐个比较抽查前 12 个 key
            for k in keys[:12]:
                check(idx.query(k) == linear_lb(data, k),
                      "%s n=%d query(%d) == 线性扫描" % (dname, n, k))
            # 空表语义（n=0 时任何 key 的落点都是 0）
            if n == 0:
                check(idx.query(123) == 0, "%s n=0 空表 -> 0" % dname)
            idx.close()
            total_cases += 1
    print("  共跑完 %d 个 分布×规模 组合" % total_cases)

    print("[1b] int32 键域边界（API 的 key 为 C int；INT_MIN/INT_MAX 本身必须正确）")
    for data, label in (([2147483647], "仅 INT_MAX"), ([-2147483648], "仅 INT_MIN"),
                        ([ -2147483648, 2147483647], "两端")):
        with lbfast.LowerBoundIndex(data) as idx:
            check(idx.query(2147483647) == bisect.bisect_left(data, 2147483647),
                  "%s 查 INT_MAX" % label)
            check(idx.query(-2147483648) == bisect.bisect_left(data, -2147483648),
                  "%s 查 INT_MIN" % label)
            check(idx.batch([-2147483648, 0, 2147483647]) ==
                  [bisect.bisect_left(data, k) for k in (-2147483648, 0, 2147483647)],
                  "%s 边界批量" % label)

    print("[2] 重复值语义：mod37(2000) 每个值恰好两次，落点必须是第一次")
    table = sorted((i * 37) % 1000 for i in range(2000))
    with lbfast.LowerBoundIndex(table) as idx:
        bad = [v for v in range(1000) if idx.query(v) != 2 * v]
        check(not bad, "1000 个重复值落点全对（错误 %d）" % len(bad))
        check(idx.batch([0, 1, 999, 1000, -1]) == [0, 2, 1998, 2000, 0],
              "关键边界批结果 %s" % idx.batch([0, 1, 999, 1000, -1]))

    print("[3] 分步 load/query/results 与封送计数")
    with lbfast.LowerBoundIndex(table) as idx:
        keys = [rng.randrange(-10, 1010) for _ in range(5000)]
        m = idx.load_keys(keys)
        check(m == 5000, "load 返回批长度")
        check(idx.marshal_in_count == 1, "一次 load = 一次批量入封送")
        idx.query_batch()
        check(idx.marshal_out_count == 0, "query_batch 不产出 Python 结果")
        out = idx.results()
        check(idx.marshal_out_count == 1, "一次 results = 一次批量出封送")
        check(out == [bisect.bisect_left(table, k) for k in keys], "分步结果正确")
        # 再来一批，计数累计但 C 调用每次仅一次（调用计数在 marshal_check 里细查）
        out2 = idx.batch(keys[:100])
        check(out2 == [bisect.bisect_left(table, k) for k in keys[:100]], "第二批正确")
        check(idx.marshal_in_count == 2 and idx.marshal_out_count == 2, "封送阶段计数累计为 2")

    print("[4] 原生 array 输入与零拷贝 batch_buffers")
    ta = array.array("i", table)
    with lbfast.LowerBoundIndex(ta) as idx:
        ka = array.array("i", [rng.randrange(-10, 1010) for _ in range(2000)])
        oa = array.array("Q", [0]) * len(ka)
        ret = idx.batch_buffers(ka, oa)
        check(ret is oa, "batch_buffers 写回并返回同一 out 缓冲")
        check(list(oa) == [bisect.bisect_left(table, k) for k in ka], "array 零拷贝结果正确")
        # 复用同一 out 缓冲跑更大批会报错而不是静默溢出
        try:
            idx.batch_buffers(ka, array.array("Q", [0]) * 10)
            check(False, "out 过短时应报错")
        except ValueError:
            check(True, "out 长度不足抛出 ValueError")

    print("[5] 缓冲跨批复用、容量只扩不缩")
    with lbfast.LowerBoundIndex(table) as idx:
        idx.batch([rng.randrange(1000) for _ in range(2000)])  # 首批触发预留
        cap0 = len(idx._keys)
        check(cap0 >= 2000, "首批后 key 缓冲容量预留到 %d" % cap0)
        for _ in range(50):
            idx.batch([rng.randrange(1000) for _ in range(2000)])
        check(len(idx._keys) == cap0, "同规模 50 批后 key 缓冲容量不变")
        idx.batch([1, 2, 3])
        check(len(idx._keys) == cap0, "小批不缩容")
        idx.batch([rng.randrange(1000) for _ in range(5000)])
        check(len(idx._keys) >= 5000 and len(idx._keys) > cap0, "更大批触发一次扩容")

    print("[6] 旧逐条基线路径仍可用且语义正确")
    small = [1, 3, 5, 7, 9]
    got = lbfast.baseline_query_all(small, [0, 1, 3, 4, 9, 100])
    check(got == [0, 0, 1, 2, 4, 5], "baseline_query_all = %s" % got)
    check(lbfast.old_lower_bound_once(small, 6) == 3, "old_lower_bound_once(6) -> 3")

    print("[7] 模块级便捷函数与上下文管理")
    check(lbfast.batch_lower_bound(list(range(1000)), [0, 999, 1000]) == [0, 999, 1000],
          "batch_lower_bound 正确")
    with lbfast.LowerBoundIndex(list(range(10))) as idx:
        check(idx.query(5) == 5, "with 语法可用")

    print("\ntest_lb_py 全部通过。")


if __name__ == "__main__":
    main()
