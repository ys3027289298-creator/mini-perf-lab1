# -*- coding: utf-8 -*-
"""top_k_fast 的 Python 侧验收测试，以 `python3 -I` 运行。"""
import array
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1  # noqa: E402


class TestTopKFast(unittest.TestCase):

    def ref_topk(self, data, k):
        return sorted(data, reverse=True)[: min(k, len(data))]

    def assertMatchesFullSort(self, data, k):
        data = list(data)
        expect = self.ref_topk(data, k)
        got = perf1.top_k_fast(array.array("i", data), k)
        self.assertEqual(got, expect)
        # 普通序列路径也要对
        got_list = perf1.top_k_fast(data, k)
        self.assertEqual(got_list, expect)

    def test_basic_and_order(self):
        data = [3, 1, 4, 1, 5, 9, 2, 6, 5, 3, 5]
        got = perf1.top_k_fast(array.array("i", data), 3)
        self.assertEqual(got, [9, 6, 5])
        self.assertEqual(got, sorted(got, reverse=True))

    def test_duplicates_multiset(self):
        # 前 10 里有大量重复，必须与完整排序的多重集一致
        data = [5] * 100 + [9, 8, 7]
        got = perf1.top_k_fast(array.array("i", data), 10)
        self.assertEqual(got, [9, 8, 7] + [5] * 7)

    def test_n_equals_ten(self):
        # 需求：只有十个元素时，结果有序且与完整排序的前十一致
        data = [random.Random(0).randint(-1000, 1000) for _ in range(10)]
        arr = array.array("i", data)
        got = perf1.top_k_fast(arr, 10)
        self.assertEqual(got, sorted(data, reverse=True))
        self.assertEqual(len(got), 10)

    def test_n_less_than_k(self):
        data = [4, -2, 4]
        got = perf1.top_k_fast(array.array("i", data), 10)
        self.assertEqual(got, [4, 4, -2])

    def test_empty_and_zero_k(self):
        self.assertEqual(perf1.top_k_fast(array.array("i"), 10), [])
        self.assertEqual(perf1.top_k_fast(array.array("i", [1, 2]), 0), [])

    def test_input_not_modified(self):
        data = [random.Random(7).randint(-10 ** 6, 10 ** 6) for _ in range(10000)]
        arr = array.array("i", data)
        before = list(arr)
        perf1.top_k_fast(arr, 10)
        self.assertEqual(list(arr), before)

    def test_only_two_marshals_per_batch(self):
        # 一百万级整批：只触发一次 C 调用，即进、出各一次封送
        n = 1_000_000
        rng = random.Random(20261211)
        arr = array.array("i", (rng.randint(-(2 ** 31), 2 ** 31 - 1)
                                for _ in range(n)))
        perf1.reset_marshal_count()
        got = perf1.top_k_fast(arr, 10)
        self.assertEqual(perf1.marshal_call_count(), 1)
        self.assertEqual(got, self.ref_topk(arr, 10))

    def test_randomized_scales(self):
        rng = random.Random(99)
        for n in (1, 2, 9, 10, 11, 100, 4097):
            for k in (1, 2, 10, 11, 64):
                data = [rng.randint(-50, 50) for _ in range(n)]
                self.assertMatchesFullSort(data, k)


if __name__ == "__main__":
    unittest.main(verbosity=2)
