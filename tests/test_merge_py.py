# -*- coding: utf-8 -*-
"""Python 侧验收：两段归并的封送次数、正确性、空输入与堆占用。

封送按"整块数据跨越 Python/C 边界"计：
  * ``_marshal_in``：把一批的全部入站数据一次转成原生 array('i')（进），
    一次批次只调一次；
  * ``_marshal_out``：把结果一次整批转回 Python list（出）。
每个 list->list 批次的进/出都恰好各 1 次，与元素个数无关；
array 入口因为数据已在原生内存，进为 0 次，出为 1 次。
"""
import array
import os
import random
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import merge_batch
from merge_batch import BatchMerger

fails = []


def check(ok, msg):
    print(("  PASS " if ok else "  FAIL ") + msg)
    if not ok:
        fails.append(msg)


def naive(a, b):
    """逐元素归并的 Python 参照实现，稳定（相等取 a 侧）。"""
    out = []
    i = j = 0
    na, nb = len(a), len(b)
    while i < na and j < nb:
        if a[i] <= b[j]:
            out.append(a[i]); i += 1
        else:
            out.append(b[j]); j += 1
    out.extend(a[i:])
    out.extend(b[j:])
    return out


class Probes(object):
    """统计一个批次里进、出各发生几次整批搬运。"""

    def __init__(self):
        self.marshal_in = 0
        self.marshal_out = 0
        self._orig_in = BatchMerger._marshal_in
        self._orig_out = BatchMerger._marshal_out

    def __enter__(self):
        orig_in = self._orig_in
        orig_out = self._orig_out

        def marshal_in(inst, a, b):
            self.marshal_in += 1
            return orig_in(inst, a, b)

        def marshal_out(inst, n):
            self.marshal_out += 1
            return orig_out(inst, n)

        BatchMerger._marshal_in = marshal_in
        BatchMerger._marshal_out = marshal_out
        return self

    def __exit__(self, *exc):
        BatchMerger._marshal_in = self._orig_in
        BatchMerger._marshal_out = self._orig_out
        return False


def main():
    rng = random.Random(20261211)

    print("--- 封送次数：list 入口每批恰好 进 1 / 出 1，与 n 无关 ---")
    for n in (0, 1, 5, 1000, 4000, 50000):
        a = sorted(rng.randrange(-10 ** 6, 10 ** 6) for _ in range(n))
        b = sorted(rng.randrange(-10 ** 6, 10 ** 6) for _ in range(n))
        merger = BatchMerger(workers=1, initial=2 * n + 16)
        with Probes() as probes:
            got = merger.merge_pair(a, b)
        check(got == naive(a, b), "n=%d 结果与逐元素归并一致" % n)
        check((probes.marshal_in, probes.marshal_out) == (1, 1),
              "n=%d 封送次数 进%d/出%d，期望 1/1"
              % (n, probes.marshal_in, probes.marshal_out))

    print("--- 结果整批取回只有一次，与 n 无关 ---")
    for n in (1000, 4000):
        a = sorted(rng.randrange(-10 ** 6, 10 ** 6) for _ in range(n))
        b = sorted(rng.randrange(-10 ** 6, 10 ** 6) for _ in range(n))
        merger = BatchMerger(workers=1, initial=2 * n + 16)
        with Probes() as probes:
            merger.merge_pair(a, b)
        check(probes.marshal_out == 1,
              "n=%d 出封送 %d 次，期望 1" % (n, probes.marshal_out))

    print("--- 两段都空、单段为空 ---")
    merger = BatchMerger()
    check(merger.merge_pair([], []) == [], "两段都空 -> []")
    check(merger.merge_pair([], [1, 2]) == [1, 2], "a 空")
    check(merger.merge_pair([1, 2], []) == [1, 2], "b 空")
    check(merger.merge_pair([2], [1]) == [1, 2], "单元素倒序")

    print("--- array 入口：排序段零封送 ---")
    a = array.array("i", sorted(rng.randrange(-1000, 1000) for _ in range(2000)))
    b = array.array("i", sorted(rng.randrange(-1000, 1000) for _ in range(2000)))
    merger = BatchMerger(workers=1, initial=4000)
    with Probes() as probes:
        n = merger.merge_arrays(a, b)
    check(n == 4000, "merge_arrays 长度正确")
    check(probes.marshal_in == 0, "merge_arrays 进封送 0 次（数据已在原生内存）")
    got = merger.result_list()
    with Probes() as probes2:
        merger.result_list()
    check(got == naive(list(a), list(b)), "merge_arrays 结果一致")
    check(probes2.marshal_out == 1, "merge_arrays 出封送 1 次")

    print("--- 不修改入参（含跨批复用、缓冲扩容路径）---")
    a = [1, 3, 5]
    b = [2, 4, 6]
    merger.merge_pair(a, b)
    check(a == [1, 3, 5] and b == [2, 4, 6], "入参保持原样")
    for trial in range(20):
        na = rng.randrange(1, 200)
        nb = rng.randrange(1, 200)
        la = sorted(rng.randrange(-9, 9) for _ in range(na))
        lb = sorted(rng.randrange(-9, 9) for _ in range(nb))
        aa = array.array("i", la)
        bb = array.array("i", lb)
        mg = BatchMerger(workers=1)          # 小缓冲，第一批就要扩容
        expect = sorted(la + lb)
        ok = True
        for _ in range(4):
            ok &= mg.merge_pair(aa, bb) == expect
            ok &= list(aa) == la and list(bb) == lb
            ok &= mg.merge_pair(la, lb) == expect
        if not ok:
            break
    check(ok, "连跑 4 批后两段入参仍与原来一致")

    print("--- 稳态不增长堆占用（tracemalloc 只看 Python 对象）---")
    import gc
    import tracemalloc
    merger = BatchMerger(initial=4000)
    a = sorted(rng.randrange(-10 ** 6, 10 ** 6) for _ in range(2000))
    b = sorted(rng.randrange(-10 ** 6, 10 ** 6) for _ in range(2000))
    for _ in range(5):
        merger.merge_pair(a, b)
    gc.collect()
    tracemalloc.start()
    start, _ = tracemalloc.get_traced_memory()
    for _ in range(50):
        merger.merge_pair(a, b)
    gc.collect()
    end, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    extra = max(0, end - start)
    check(extra < 2000 * 4 * 0.20,
          "50 批净增 %.1f KiB，不超过结果（%d KiB）的两成"
          % (extra / 1024, 4000 * 4 / 1024))

    print("--- 与内置 sorted 对齐（多组随机规模）---")
    for n in (1, 2, 3, 7, 64, 511, 1024, 4097):
        a = [rng.randrange(-50, 50) for _ in range(n)]
        b = [rng.randrange(-50, 50) for _ in range(n)]
        a.sort(); b.sort()
        got = BatchMerger(workers=1).merge_pair(a, b)
        check(got == sorted(a + b), "n=%d 与 sorted(a+b) 一致" % n)

    print()
    if fails:
        print("merge python check FAILED: %d 项" % len(fails))
        return 1
    print("merge python check 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
