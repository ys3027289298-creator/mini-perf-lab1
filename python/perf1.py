# -*- coding: utf-8 -*-
"""ctypes 绑定：把 C 里的 20 个例程接出来。"""
import array
import ctypes
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_LIB = None
for cand in (
    os.path.join(_ROOT, "build", "plain", "libperf1.so"),
    os.path.join(_ROOT, "build", "asan", "libperf1.so"),
    os.path.join(_ROOT, "libperf1.so"),
):
    if os.path.exists(cand):
        _LIB = ctypes.CDLL(cand)
        break
if _LIB is None:
    raise RuntimeError("找不到 libperf1.so，先跑 make")

_I = ctypes.POINTER(ctypes.c_int)
_SZ = ctypes.c_size_t
_LG = ctypes.c_long

for _name in ("p1_bubble_sort", "p1_insertion_sort", "p1_selection_sort",
              "p1_merge_sort", "p1_quick_sort", "p1_heap_sort"):
    getattr(_LIB, _name).argtypes = [_I, _SZ]
    getattr(_LIB, _name).restype = None

for _name in ("p1_binary_search", "p1_lower_bound", "p1_upper_bound"):
    getattr(_LIB, _name).argtypes = [_I, _SZ, ctypes.c_int]
    getattr(_LIB, _name).restype = _LG

_LIB.p1_upper_bound_batch.argtypes = [_I, _SZ, _I, _SZ, ctypes.POINTER(_LG)]
_LIB.p1_upper_bound_batch.restype = None

_LIB.p1_kth_smallest.argtypes = [_I, _SZ, _SZ]
_LIB.p1_kth_smallest.restype = ctypes.c_int
_LIB.p1_top_k.argtypes = [_I, _SZ, _I, _SZ]
_LIB.p1_top_k.restype = None
_LIB.p1_merge_sorted.argtypes = [_I, _SZ, _I, _SZ, _I]
_LIB.p1_merge_sorted.restype = _SZ
_LIB.p1_dedup_sorted.argtypes = [_I, _SZ, _I]
_LIB.p1_dedup_sorted.restype = _SZ
_LIB.p1_dedup_hash.argtypes = [_I, _SZ, _I]
_LIB.p1_dedup_hash.restype = _SZ
_LIB.p1_partition.argtypes = [_I, _SZ, ctypes.c_int, ctypes.POINTER(_SZ)]
_LIB.p1_partition.restype = None
_LIB.p1_rotate.argtypes = [_I, _SZ, _SZ]
_LIB.p1_rotate.restype = None
_LIB.p1_shuffle.argtypes = [_I, _SZ, ctypes.c_uint]
_LIB.p1_shuffle.restype = None
_LIB.p1_sample_k.argtypes = [_I, _SZ, _I, _SZ, ctypes.c_uint]
_LIB.p1_sample_k.restype = _SZ
_LIB.p1_count_inversions.argtypes = [_I, _SZ]
_LIB.p1_count_inversions.restype = _SZ
_LIB.p1_range_sum.argtypes = [_I, _SZ, _SZ, _SZ]
_LIB.p1_range_sum.restype = _LG


def _arr(seq):
    return (ctypes.c_int * len(seq))(*seq)


def sort(kind, seq):
    a = _arr(seq)
    getattr(_LIB, "p1_%s_sort" % kind)(a, len(seq))
    return list(a)


def search(seq, key):
    a = _arr(seq)
    return _LIB.p1_binary_search(a, len(seq), key)


def upper_bound(seq, key):
    a = _arr(seq)
    return _LIB.p1_upper_bound(a, len(seq), key)


def upper_bound_batch(seq, keys):
    """整批一次 native 调用：keys 进去一次，结果数组出来一次，中间无逐条封送。"""
    a = _arr(seq)
    ks = (ctypes.c_int * len(keys))(*keys)
    out = (ctypes.c_long * len(keys))()
    _LIB.p1_upper_bound_batch(a, len(seq), ks, len(keys), out)
    return list(out)


class UpperBoundIndex:
    """服务端索引路径：排序数组常驻，批量查询只过两次封送（keys 进、results 出）。

    排序大数组只在构造时封送一次，之后每批查询不再重拷；查询缓冲也复用，
    避免每批重新分配。
    """

    def __init__(self, sorted_seq):
        n = len(sorted_seq)
        self._n = n
        self._a = (ctypes.c_int * n)(*sorted_seq)
        self._cap = 0
        self._keys = None
        self._out = None

    def query(self, keys):
        """keys 可为 list 或 array.array('i')；后者零拷贝取地址，是服务端热路径形态。"""
        nk = len(keys)
        kb, owns_kb = self._key_view(keys, nk)
        if nk > self._cap:
            self._out = (ctypes.c_long * nk)()
            self._cap = nk
        try:
            _LIB.p1_upper_bound_batch(self._a, self._n, kb, nk, self._out)
        finally:
            if owns_kb:
                self._keys = kb  # 自持有的拷贝保活；零拷贝视图仅本次有效
        return list(self._out[:nk])

    def query_into(self, keys):
        """热路径：结果留在原生 c_long 缓冲里返回，不转 Python list。

        结果位置直接落数据库基准表时省掉出端封送；返回的缓冲归索引对象所有，
        下次调用会复用，调用方需即时消费。
        """
        nk = len(keys)
        kb, owns_kb = self._key_view(keys, nk)
        if nk > self._cap:
            self._out = (ctypes.c_long * nk)()
            self._cap = nk
        try:
            _LIB.p1_upper_bound_batch(self._a, self._n, kb, nk, self._out)
        finally:
            if owns_kb:
                self._keys = kb
        return self._out, nk

    def _key_view(self, keys, nk):
        """取 keys 的 c_int 视图：array.array 零拷贝；list 走一次紧凑封送。

        返回 (视图, 是否自持拷贝)。零拷贝视图绑定调用方的 array 缓冲，
        调用方必须在 native 调用期间保持该 array 存活。
        """
        if isinstance(keys, array.array):
            if keys.typecode != "i":
                raise ValueError("keys 数组需要 typecode='i'（c_int）")
            return (ctypes.c_int * nk).from_buffer(keys), False
        kb = (ctypes.c_int * nk)(*keys)
        return kb, True


def kth(seq, k):
    a = _arr(seq)
    return _LIB.p1_kth_smallest(a, len(seq), k)


def top_k(seq, k):
    a = _arr(seq)
    out = (ctypes.c_int * k)()
    _LIB.p1_top_k(a, len(seq), out, k)
    return list(out)


def dedup(seq, kind="sorted"):
    a = _arr(seq)
    out = (ctypes.c_int * len(seq))()
    n = (_LIB.p1_dedup_sorted if kind == "sorted" else _LIB.p1_dedup_hash)(a, len(seq), out)
    return list(out)[:n]


def inversions(seq):
    a = _arr(seq)
    return _LIB.p1_count_inversions(a, len(seq))


def range_sum(seq, lo, hi):
    a = _arr(seq)
    return _LIB.p1_range_sum(a, len(seq), lo, hi)
