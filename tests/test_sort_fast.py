# -*- coding: utf-8 -*-
"""p1_sort_fast 的 Python 侧验收测试，以 `python3 -I tests/test_sort_fast.py` 运行。"""
import array
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1  # noqa: E402


class TestSortFast(unittest.TestCase):

    def ref(self, data):
        return sorted(data)

    def assertMatchesSorted(self, data):
        data = list(data)
        expect = self.ref(data)
        self.assertEqual(perf1.sort_fast(data), expect)
        # array 零拷贝路径
        got = perf1.sort_buffer_fast(array.array("i", data))
        self.assertEqual(list(got), expect)
        # 常驻缓冲排序器
        self.assertEqual(perf1.FastSorter().sort(data), expect)

    def test_basic_ascending(self):
        data = [3, 1, 4, 1, 5, 9, 2, 6, 5, 3, 5]
        self.assertEqual(perf1.sort_fast(data), sorted(data))

    def test_randomized_small_and_block_boundaries(self):
        rng = random.Random(20261211)
        # 覆盖单块、分块阈值 80000 两侧、16 万验收规模，以及多块（>2 块）的 20/50 万
        for n in (0, 1, 2, 3, 17, 100, 1500, 3000, 79999, 80000, 80001,
                  100000, 160000, 200000, 500000):
            data = [rng.randint(-(2 ** 31), 2 ** 31 - 1) for _ in range(n)]
            self.assertMatchesSorted(data)

    def test_sorted_input_identity(self):
        # 需求：已升序输入，输出与原输入逐个相等
        rng = random.Random(7)
        for n in (2, 100, 1500, 3000):
            data = sorted(rng.randint(-10 ** 6, 10 ** 6) for _ in range(n))
            buf = array.array("i", data)
            perf1.sort_buffer_fast(buf)
            self.assertEqual(list(buf), data)

    def test_negatives_and_extremes(self):
        data = [-(2 ** 31), 2 ** 31 - 1, 0, -1, 1, -(2 ** 31), 2 ** 31 - 1]
        self.assertEqual(perf1.sort_fast(data), sorted(data))

    def test_all_equal_and_duplicates(self):
        self.assertEqual(perf1.sort_fast([7] * 1000), [7] * 1000)
        data = [(i * 37) % 10 for i in range(5000)]   # 大量重复
        self.assertEqual(perf1.sort_fast(data), sorted(data))

    def test_descending(self):
        data = list(range(200000, 0, -1))
        self.assertEqual(perf1.sort_fast(data), list(range(1, 200001)))

    def test_narrow_range_skew(self):
        # 高字节几乎恒定的偏斜分布，逼出分块/归并路径
        rng = random.Random(5)
        data = [rng.randint(0, 999) for _ in range(160000)]
        self.assertEqual(perf1.sort_fast(data), sorted(data))

    def test_input_not_modified_for_list_path(self):
        # list 便捷路径不应改写入参（内部转成独立 ctypes 数组）
        rng = random.Random(11)
        data = [rng.randint(-1000, 1000) for _ in range(10000)]
        before = list(data)
        perf1.sort_fast(data)
        self.assertEqual(data, before)

    def test_array_typecode_guard(self):
        with self.assertRaises(TypeError):
            perf1.sort_buffer_fast(array.array("l", [1, 2, 3]))

    def test_single_c_call_per_batch(self):
        # 整批只触发一次 C 排序调用（进、出各一次封送）
        perf1.reset_marshal_count()
        data = array.array("i", (random.Random(0).randint(-1000, 1000)
                                 for _ in range(160000)))
        perf1.sort_buffer_fast(data)
        self.assertEqual(perf1.marshal_call_count(), 1)
        self.assertEqual(list(data), sorted(data))

    def test_fast_sorter_reuses_scratch(self):
        sorter = perf1.FastSorter(initial=1000)
        rng = random.Random(3)
        first = [rng.randint(-100, 100) for _ in range(1000)]
        self.assertEqual(sorter.sort(first), sorted(first))
        cap_after_small = sorter._cap
        # 更大的批次会增长缓冲，但不会超过硬上限
        big = [rng.randint(-(2 ** 31), 2 ** 31 - 1) for _ in range(160000)]
        self.assertEqual(sorter.sort(big), sorted(big))
        self.assertLessEqual(sorter._cap, perf1._SORT_FAST_SCRATCH_CAP)
        self.assertGreaterEqual(sorter._cap, cap_after_small)


if __name__ == "__main__":
    unittest.main(verbosity=2)
