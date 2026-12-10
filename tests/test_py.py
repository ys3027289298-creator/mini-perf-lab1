# -*- coding: utf-8 -*-
"""Python 批量接口的正确性与语义测试。直接 `python3 tests/test_py.py` 运行。"""
import array
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("  ok:", msg)


def main():
    rng = random.Random(20261210)
    fails = 0

    # 1) 两种算法在多分布、多规模下都与系统 sorted 完全一致
    print("[1] 正确性：与 sorted 完全一致（含负数/重复/边界）")
    distributions = {
        "随机窄域": lambda n: [rng.randrange(-500, 500) for _ in range(n)],
        "全范围": lambda n: [rng.randint(-2 ** 31, 2 ** 31 - 1) for _ in range(n)],
        "有序": lambda n: list(range(n)),
        "逆序": lambda n: list(range(n, 0, -1)),
        "全相等": lambda n: [7] * n,
        "极端值": lambda n: [(-2 ** 31) if i % 2 else (2 ** 31 - 1) for i in range(n)],
        "少量取值": lambda n: [rng.randrange(-3, 4) for _ in range(n)],
    }
    sizes = [0, 1, 2, 3, 23, 24, 25, 100, 2000, 20000]
    for algo in ("radix", "introsort"):
        sorter = perf1.BatchSorter(algorithm=algo)
        for dname, gen in distributions.items():
            for n in sizes:
                data = gen(n)
                ref = sorted(data)
                got = sorter.sort_fast(data)
                check(got == ref, f"{algo:9s} {dname} n={n} 与 sorted 一致")
                check(sorter.is_sorted(), f"{algo:9s} {dname} n={n} is_sorted")

    # 2) 零拷贝路径：sort_buffer 原地、返回同一对象、不改输入语义之外的东西
    print("[2] sort_buffer 原地零拷贝")
    sorter = perf1.BatchSorter()
    for n in (2000, 20000):
        data = [rng.randrange(-1000, 1000) for _ in range(n)]
        buf = array.array("i", data)
        ident_before = id(buf)
        ret = sorter.sort_buffer(buf)
        check(ret is buf and id(ret) == ident_before, f"n={n} 返回同一个 array 对象")
        check(list(buf) == sorted(data), f"n={n} 原地排序结果正确")

    # 3) 幂等：同一批排两次结果相同
    print("[3] 幂等：同批排两次结果相同")
    sorter = perf1.BatchSorter()
    data = [rng.randrange(-1000, 1000) for _ in range(5000)]
    buf = array.array("i", data)
    sorter.sort_buffer(buf)
    first = list(buf)
    sorter.sort_buffer(buf)
    second = list(buf)
    check(first == second, "sort_buffer 第二次结果与第一次相同")
    check(first == sorted(data), "幂等且正确")

    sorter2 = perf1.BatchSorter()
    r1 = sorter2.sort_fast(data)
    r2 = sorter2.sort_fast(data)
    check(r1 == r2 == sorted(data), "sort_fast 同批两次结果相同且正确")

    # 4) 缓冲复用：稳态下容量固定、批处理不产生新的大块分配
    print("[4] 缓冲跨批复用，稳态不增长")
    sorter = perf1.BatchSorter(initial=2000)
    cap0 = sorter.capacity
    check(cap0 >= 2000, "initial 预留容量生效")
    for _ in range(100):
        sorter.sort_fast([rng.randrange(1000) for _ in range(2000)])
    check(sorter.capacity == cap0, "100 批同规模后容量不变（无重复大块分配）")
    # 更小的批也不缩容
    sorter.sort_fast([1, 2, 3])
    check(sorter.capacity == cap0, "小批不导致缩容/重分配")
    # 更大的批只增长一次
    sorter.sort_fast([rng.randrange(1000) for _ in range(4000)])
    cap1 = sorter.capacity
    check(cap1 >= 4000 and cap1 > cap0, "更大批次触发一次增长")
    sorter.sort_fast([rng.randrange(1000) for _ in range(4000)])
    check(sorter.capacity == cap1, "增长后再次稳定")

    # 5) load/sort/work/to_list 分步语义与封送边界
    print("[5] load+sort+to_list 分步路径")
    sorter = perf1.BatchSorter()
    data = [rng.randrange(-1000, 1000) for _ in range(3000)]
    n = sorter.load(data)
    check(n == 3000, "load 返回批长度")
    check(len(sorter.work) == 3000, "work 视图长度为本批 n")
    sorter.sort()
    check(sorter.to_list() == sorted(data), "sort 后 to_list 正确")
    # array 输入走 memmove 路径
    src = array.array("i", data)
    sorter.load(src)
    sorter.sort()
    check(sorter.to_list() == sorted(data), "array 输入（memmove）结果正确")
    check(list(src) == data, "load 不修改调用方的源 array")

    # 6) 模块级便捷函数
    print("[6] sort_fast 模块级函数")
    data = [rng.randrange(-100, 100) for _ in range(1000)]
    check(perf1.sort_fast(data) == sorted(data), "radix 默认正确")
    check(perf1.sort_fast(data, "introsort") == sorted(data), "introsort 可选正确")

    # 7) 旧接口仍可用（基线回归）
    print("[7] 旧逐条接口回归")
    check(perf1.sort("insertion", [3, 1, 2]) == [1, 2, 3], "旧 sort 仍工作")

    print("\n全部通过。")


if __name__ == "__main__":
    main()
