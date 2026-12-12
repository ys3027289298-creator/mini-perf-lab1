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

# ---- 有序集合差：单次 C 调用，out 按两序列长度之和分配 ----
_LIB.p1_diff_sorted.argtypes = [_I, _SZ, _I, _SZ, _I]
_LIB.p1_diff_sorted.restype = _SZ
_LIB.p1_diff_sorted_naive.argtypes = [_I, _SZ, _I, _SZ, _I]
_LIB.p1_diff_sorted_naive.restype = _SZ


def _arr(seq):
    return (ctypes.c_int * len(seq))(*seq)


def sort(kind, seq):
    a = _arr(seq)
    getattr(_LIB, "p1_%s_sort" % kind)(a, len(seq))
    return list(a)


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


def diff_sorted(a, b):
    """有序序列集合差：返回 a 中出现、b 中不出现的不同值（升序、去重）。"""
    ca, cb = _arr(a), _arr(b)
    out = (ctypes.c_int * (len(a) + len(b)))()
    n = _LIB.p1_diff_sorted(ca, len(a), cb, len(b), out)
    return list(out)[:n]


def diff_sorted_naive(a, b):
    """旧的多重集逐个配对路径，仅留作对拍与基线（结果可能含重复）。"""
    ca, cb = _arr(a), _arr(b)
    out = (ctypes.c_int * (len(a) + len(b)))()
    n = _LIB.p1_diff_sorted_naive(ca, len(a), cb, len(b), out)
    return list(out)[:n]


def diff_sorted_buffer(ca, cb, out=None):
    """零拷贝路径：入参为 array('i')，out 按两序列长度之和分配，返回 (out, n)。

    输出缓冲走 ctypes 的裸分配（malloc，不预清零）：array('i', bytes(...))
    会把 72MB 逐页写零并触发缺页，光分配就比内核本身慢几倍；内核只写前 n 个
    元素，未触达的页根本不会落地。返回的 out 是 ctypes 数组，取前 n 个元素用
    out[:n]；调用方也可传入复用的缓冲，稳态下计时只剩一次 C 调用。
    """
    import array
    if not (isinstance(ca, array.array) and isinstance(cb, array.array)):
        raise TypeError("ca、cb 必须是 array('i')")
    cap = len(ca) + len(cb)
    if out is None:
        out = (ctypes.c_int * cap)()
    elif len(out) < cap:
        raise ValueError("out 容量需 >= len(ca) + len(cb)")
    n = _LIB.p1_diff_sorted(
        (ctypes.c_int * len(ca)).from_buffer(ca), len(ca),
        (ctypes.c_int * len(cb)).from_buffer(cb), len(cb),
        out,
    )
    return out, n
