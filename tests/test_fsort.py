# -*- coding: utf-8 -*-
"""fsort 绑定与 sortdb 的单元测试（标准库 unittest）。

运行：python3 -I -m unittest discover -s tests -p 'test_fsort.py'
"""
import array
import os
import random
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))

import fsort  # noqa: E402
import sortdb  # noqa: E402


class TestFSortKernel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sorter = fsort.BatchSorter(kernel="hybrid")

    def test_01_library_and_c_selfcheck(self):
        self.assertIn("fsort-hybrid", fsort.KERNEL)
        self.assertEqual(fsort.selfcheck(), 0)

    def test_02_matches_sorted_enumeration(self):
        for n in list(range(0, 130)) + [255, 256, 257, 1000, 4096]:
            data = [(i * 37) % 1000 - 500 for i in range(n)]
            self.assertEqual(fsort.sort_i32(data), sorted(data), "mod n=%d" % n)
            data2 = list(range(n - 1, -1, -1))
            self.assertEqual(fsort.sort_i32(data2), sorted(data2), "rev n=%d" % n)

    def test_03_random_full_int32(self):
        rng = random.Random(20261211)
        for _ in range(60):
            n = rng.randrange(1, 3000)
            data = [rng.randrange(-2147483648, 2147483648) for _ in range(n)]
            self.assertEqual(fsort.sort_i32(data), sorted(data))

    def test_04_edge_values_and_duplicates(self):
        cases = [
            [2147483647, 0, -2147483648, -1, 1],
            [7, 7, 7, 1, 1, 0, 0, -3, -3],
            [100, -100, 0, 0, 100, -100],
            [2], [0], [],
        ]
        for c in cases:
            self.assertEqual(fsort.sort_i32(c), sorted(c), c)

    def test_05_sorted_fastpath_counts_n_minus_1(self):
        buf = array.array("i", list(range(2000)))
        st = self.sorter.sort_buffer(buf)
        self.assertEqual(st["comparisons"], 1999)
        self.assertAlmostEqual(st["cmp_per_n"], 1.0, places=3)
        self.assertEqual(list(buf), list(range(2000)))

    def test_06_cmp_ratio_under_20n_canonical_2k(self):
        data = [(i * 37) % 1000 for i in range(2000)]
        buf = array.array("i", data)
        st = self.sorter.sort_buffer(buf)
        self.assertLessEqual(st["cmp_per_n"], 20.0)
        self.assertEqual(list(buf), sorted(data))

    def test_07_determinism(self):
        data = [(i * 31 + 7) % 997 for i in range(5000)]
        a = fsort.sort_i32(data)
        b = fsort.sort_i32(data)
        self.assertEqual(a, b)
        self.assertEqual(a, sorted(data))

    def test_08_sort_list_two_marshals(self):
        data = [(i * 37) % 1000 for i in range(2000)]
        out, st = self.sorter.sort_list(data)
        self.assertEqual(out, sorted(data))
        self.assertEqual(st["marshal_crossings"], 2)
        self.assertEqual(st["ffi_calls"], 1)
        self.assertGreaterEqual(st["marshal_in_us"], 0.0)
        self.assertGreaterEqual(st["marshal_out_us"], 0.0)
        # 输入列表不被修改
        self.assertEqual(data[0], 0)

    def test_09_ffi_entry_called_once_per_batch(self):
        calls = {"n": 0}
        orig = fsort._LIB.fs_sort_i32

        def counting(addr, n):
            calls["n"] += 1
            return orig(addr, n)

        fsort._LIB.fs_sort_i32 = counting
        try:
            data = [(i * 13) % 500 for i in range(1000)]
            _o, _st = self.sorter.sort_list(data)
            self.assertEqual(calls["n"], 1)
            buf = array.array("i", data)
            self.sorter.sort_buffer(buf)
            self.assertEqual(calls["n"], 2)
        finally:
            fsort._LIB.fs_sort_i32 = orig

    def test_10_sort_buffer_rejects_list(self):
        with self.assertRaises(TypeError):
            self.sorter.sort_buffer([1, 2, 3])

    def test_11_introsort_reference_kernel_correct(self):
        data = [(i * 41) % 1000 for i in range(2000)]
        buf = array.array("i", data)
        fsort._LIB.fs_cmp_reset()
        fsort._LIB.fs_introsort_i32(buf.buffer_info()[0], len(buf))
        self.assertEqual(list(buf), sorted(data))
        self.assertLess(fsort.cmp_count(), 20 * len(data) + 1)


class TestSortDB(unittest.TestCase):
    def test_db_insert_and_summary(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        try:
            conn = sortdb.connect(tmp.name)
            rid = sortdb.insert_batch(
                conn, n=2000, pattern="mod37", algorithm="test",
                comparisons=28, cmp_per_n=0.014, sort_us=14.3, total_us=40.0,
                marshal_crossings=2, ffi_calls=1, heap_extra_bytes=0,
                heap_ratio=0.0, correct=1, source="test")
            self.assertGreater(rid, 0)
            rows = sortdb.recent_batches(conn, limit=10)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["n"], 2000)
            sortdb.insert_acceptance(conn, [{"id": "C1", "name": "x", "ok": True,
                                             "detail": "d"}], "report.json")
            s = sortdb.summary(conn)
            self.assertEqual(s["total"]["batches"], 1)
            self.assertTrue(s["acceptance_all_pass"])
            conn.close()
        finally:
            os.unlink(tmp.name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
