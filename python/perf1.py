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

# ---- 批处理排序卡：高速 LSD 基数内核（src/p1_fast_sort.c） ----
_LIB.p1_fast_sort.argtypes = [_I, _SZ]
_LIB.p1_fast_sort.restype = None
_LIB.p1_sort_radix_buf.argtypes = [_I, _SZ, _I]
_LIB.p1_sort_radix_buf.restype = None
_LIB.p1_sort_engine_name.argtypes = []
_LIB.p1_sort_engine_name.restype = ctypes.c_char_p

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
        # 高速批处理路径：list -> array('i') 整块封送（第 1 次）->
        # 一次 C 内核原地排序 -> list 整块回读（第 2 次），与 n 无关。
        return fast_sort(seq)
    a = _arr(seq)
    getattr(_LIB, "p1_%s_sort" % kind)(a, len(seq))
    return list(a)


def fast_sort(seq):
    """list/tuple 进、升序 list 出的高速路径（整批恰好两次批量封送）。"""
    import array as _array
    buf = _array.array("i", seq)
    if len(buf) >= 2:
        ptr = (ctypes.c_int * len(buf)).from_buffer(buf)
        _LIB.p1_fast_sort(ptr, len(buf))
    return list(buf)


def sort_buffer(buf):
    """零拷贝主路径：buf 必须是 typecode='i' 的 array.array，
    直接在其原生缓冲上调用 p1_fast_sort 原地排序并返回 buf。
    排序段只有一次 ctypes C 入口、零逐元素封送；工作区在 C 内静态复用。"""
    import array as _array
    if not isinstance(buf, _array.array) or buf.typecode != "i":
        raise TypeError("sort_buffer 需要 typecode='i' 的 array.array")
    n = len(buf)
    if n >= 2:
        ptr = (ctypes.c_int * n).from_buffer(buf)
        _LIB.p1_fast_sort(ptr, n)
    return buf


def engine_name():
    """C 侧高速内核标识（落库 engine 列 / /health 用）。"""
    return _LIB.p1_sort_engine_name().decode("utf-8")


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
