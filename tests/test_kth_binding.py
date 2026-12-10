# -*- coding: utf-8 -*-
"""ctypes 绑定与整批封送计数的 Python 侧对拍（make test-py）。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "python"))

import perf1  # noqa: E402


class KthBindingTests(unittest.TestCase):
    def setUp(self):
        perf1.reset_marshal_audit()

    def test_headline_and_convention(self):
        data = [(i * 37) % 1000 for i in range(2000)]
        self.assertEqual(perf1.kth_fast(data, 10), 5)   # 仓库 0-based 约定的“第十个”
        self.assertEqual(perf1.kth_fast(data, 9), 4)     # 1-based 第十小
        self.assertEqual(perf1.kth_fast(data, 0), min(data))
        self.assertEqual(perf1.kth_fast(data, 1999), max(data))

    def test_matches_sorted_all_edges(self):
        cases = [
            [1], [1, 2], [2, 1], [42] * 64,
            [0, -1, -2**31, 2**31 - 1, 0, -1],
            [(i * 37) % 1000 for i in range(2000)],
            [i % 7 - 3 for i in range(500)],
            list(range(1000, 0, -1)),
            list(range(100)),
        ]
        for data in cases:
            s = sorted(data)
            ks = {0, 1, min(10, len(data) - 1), len(data) // 2,
                  max(0, len(data) - 2), len(data) - 1}
            for k in ks:
                if 0 <= k < len(data):
                    self.assertEqual(perf1.kth_fast(data, k), s[k],
                                     msg="n=%d k=%d" % (len(data), k))

    def test_resident_array_path(self):
        import array
        data = [(i * 13) % 97 - 48 for i in range(1000)]
        buf = array.array("i", data)
        for k in (0, 10, 500, 999):
            self.assertEqual(perf1.kth_array(buf, k), sorted(data)[k])
        self.assertEqual(perf1.MARSHAL_AUDIT["kth_array_calls"], 4)

    def test_batch_one_native_call_two_blocks(self):
        jobs = [
            ([(i * 37) % 1000 for i in range(2000)], 10),
            (list(range(100)), 10),
            ([42] * 50, 0),
            ([-5, -1, -100, 3, 2], 4),
            ([2**40 + 7, 2**40 + 1, -2**41], 1),  # int32 域外 -> Python 兜底
        ]
        rep = perf1.kth_batch_report(jobs)
        self.assertEqual(rep["native_calls"], 1)
        self.assertEqual(rep["marshal_blocks"], 2)
        self.assertEqual(rep["engine"], "mixed")
        for i, (data, k) in enumerate(jobs):
            self.assertEqual(rep["results"][i]["value"], sorted(data)[k], msg="job %d" % i)
        self.assertGreaterEqual(rep["results"][0]["ns"], 0)
        # 审计：一次批量原生调用、两个整块
        self.assertEqual(perf1.MARSHAL_AUDIT["batch_native_calls"], 1)
        self.assertEqual(perf1.MARSHAL_AUDIT["bulk_input_blocks"], 1)
        self.assertEqual(perf1.MARSHAL_AUDIT["bulk_output_blocks"], 1)
        self.assertEqual(perf1.MARSHAL_AUDIT["python_fallback_jobs"], 1)
        # 精简 API
        self.assertEqual(perf1.kth_batch([(jobs[1][0], 10)]), [10])

    def test_empty_batch(self):
        rep = perf1.kth_batch_report([])
        self.assertEqual(rep["results"], [])
        self.assertEqual(rep["native_calls"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
