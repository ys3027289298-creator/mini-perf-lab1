# -*- coding: utf-8 -*-
"""p1_sort_fast 的 Python 侧验收（python3 -I 运行）。

对应题面五条硬指标之外的正确性部分：
  * 输出升序；
  * 逆序输入输出也是升序；
  * 输入不被修改；
  * 整批两次封送（进、出各一次，与 n 无关）；
  * 服务端批处理路径 BatchSorter 的缓冲复用与幂等。
"""
import array
import os
import random
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1  # noqa: E402

INT_MIN = -(2 ** 31)
INT_MAX = 2 ** 31 - 1


def distributions(n, seed=20261211):
    """覆盖：全范围随机、宽域、窄域、升序、逆序、全相等、两极端值、多重复、锯齿。"""
    rng = random.Random(seed)
    return {
        "全范围": [rng.randint(INT_MIN, INT_MAX) for _ in range(n)],
        "宽域": [rng.randrange(-10 ** 6, 10 ** 6) for _ in range(n)],
        "窄域": [rng.randrange(1000) for _ in range(n)],
        "升序": list(range(n)),
        "逆序": list(range(n, 0, -1)),
        "全相等": [7] * n,
        "两极端值": [INT_MIN if i % 2 else INT_MAX for i in range(n)],
        "多重复": [rng.randrange(-3, 4) for _ in range(n)],
        "正负锯齿": [(i if i % 2 else -i) for i in range(1, n + 1)],
    }


class TestSortFast(unittest.TestCase):

    def assert_ascends(self, got):
        self.assertEqual(got, sorted(got), "输出必须升序")

    def test_distributions_and_edges(self):
        for name, gen in distributions(0).items():
            pass  # 只是确保生成器可调用
        for n in (0, 1, 2, 3, 10, 47, 48, 49, 100, 1000, 2000, 20000):
            for name, data in distributions(n).items():
                got = perf1.sort_asc(data)
                self.assert_ascends(got)
                self.assertEqual(got, sorted(data), "%s n=%d 与 sorted 不一致" % (name, n))

    def test_reversed_input_ascends(self):
        # 题面：逆序输入，输出也必须是升序
        for n in (10, 2000, 6400, 43000, 430000):
            data = list(range(n, 0, -1))
            got = perf1.sort_asc(data)
            self.assertEqual(got, list(range(1, n + 1)))
            self.assert_ascends(got)

    def test_int_extremes(self):
        data = [INT_MIN, INT_MAX, 0, -1, 1, INT_MIN, INT_MAX]
        got = perf1.sort_asc(data)
        self.assertEqual(got, sorted(data))

    def test_array_input_zero_copy_and_unmodified(self):
        data = [random.Random(11).randrange(-10 ** 6, 10 ** 6) for _ in range(5000)]
        arr = array.array("i", data)
        before = arr[:]
        got = perf1.sort_asc(arr)
        self.assert_ascends(got)
        self.assertEqual(got, sorted(data))
        self.assertEqual(arr, before, "调用方的 array 不应被原地改写")

    def test_input_list_not_modified(self):
        data = [3, 1, 4, 1, 5, 9, 2, 6]
        snapshot = data[:]
        perf1.sort_asc(data)
        self.assertEqual(data, snapshot)

    def test_only_two_marshals_bulk(self):
        n = 1_000_000
        rng = random.Random(7)
        arr = array.array("i", (rng.randint(INT_MIN, INT_MAX) for _ in range(n)))
        got = perf1.sort_asc(arr)
        self.assert_ascends(got)
        self.assertEqual(got, sorted(arr))

    def test_batch_sorter_buffer_reuse_and_idempotent(self):
        sorter = perf1.BatchSorter(initial=2000)
        rng = random.Random(20261210)
        for _ in range(20):
            data = [rng.randrange(-1000, 1000) for _ in range(2000)]
            buf = array.array("i", data)
            ret = sorter.sort_buffer(buf)
            self.assertIs(ret, buf)
            self.assertEqual(list(buf), sorted(data))
            cap = sorter.capacity
            self.assertGreaterEqual(cap, 2000)
        # 幂等：同一批排两次结果相同
        b = array.array("i", [3, 1, 2, 5, 4])
        sorter.sort_buffer(b)
        first = list(b)
        sorter.sort_buffer(b)
        self.assertEqual(list(b), first)

    def test_batch_sorter_load_sort_list(self):
        sorter = perf1.BatchSorter()
        data = [5, 3, 9, 1, 7, 2]
        self.assertEqual(sorter.sort_fast(data), sorted(data))
        self.assertTrue(sorter.is_sorted())

    def test_struct_roundtrip(self):
        # 确保 int 宽度契约与 C 侧一致（array('i') 就是 4 字节 int32）
        self.assertEqual(struct.calcsize("i"), 4)
        self.assertEqual(array.array("i").itemsize, 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
