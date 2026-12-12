# -*- coding: utf-8 -*-
"""ctypes 绑定：把 C 里的 20 个例程接出来。"""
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

# 大规模快排序路径：p1_fast_sort 是新内核；p1_radix_sort 已转调该内核。
for _name in ("p1_fast_sort", "p1_radix_sort", "p1_radix_sort_naive",
              "p1_shell_sort", "p1_cycle_sort"):
    try:
        getattr(_LIB, _name).argtypes = [_I, _SZ]
        getattr(_LIB, _name).restype = None
    except AttributeError:
        pass
try:
    _LIB.p1_fast_cutoff.argtypes = []
    _LIB.p1_fast_cutoff.restype = ctypes.c_int
except AttributeError:
    pass

for _name in ("p1_binary_search", "p1_lower_bound", "p1_upper_bound"):
    getattr(_LIB, _name).argtypes = [_I, _SZ, ctypes.c_int]
    getattr(_LIB, _name).restype = _LG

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
    if kind == "fast":
        return sort_fast(seq)
    a = _arr(seq)
    getattr(_LIB, "p1_%s_sort" % kind)(a, len(seq))
    return list(a)


def sort_fast(seq):
    """新高速内核的 list 路径：list 进、C 就地排、list 出。"""
    a = _arr(seq)
    _LIB.p1_fast_sort(a, len(seq))
    return list(a)


def sort_fast_buffer(buf):
    """零拷贝原生缓冲路径：buf 必须是 array('i')，整块交给 C 就地排序。

    27M/54M 验收计时走这条路径，避免千万级 Python int 的封送开销；
    返回同一个 buf（已被就地排成升序）。
    """
    import array as _array
    if not isinstance(buf, _array.array) or buf.typecode != "i":
        raise TypeError("sort_fast_buffer 需要 array('i')")
    ptr = ctypes.cast(buf.buffer_info()[0], _I)
    _LIB.p1_fast_sort(ptr, len(buf))
    return buf


def radix_sort_buffer(buf):
    """既有 p1_radix_sort 入口（现已转调同一快内核）的零拷贝路径。"""
    import array as _array
    if not isinstance(buf, _array.array) or buf.typecode != "i":
        raise TypeError("radix_sort_buffer 需要 array('i')")
    ptr = ctypes.cast(buf.buffer_info()[0], _I)
    _LIB.p1_radix_sort(ptr, len(buf))
    return buf


def fast_cutoff():
    try:
        return int(_LIB.p1_fast_cutoff())
    except AttributeError:
        return -1


def search(seq, key):
    a = _arr(seq)
    return _LIB.p1_binary_search(a, len(seq), key)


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
