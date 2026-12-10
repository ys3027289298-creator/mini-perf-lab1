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

# ---- 验收用生产排序（src/p1_fast.c，已链入 libperf1.so） ----
_LIB.p1_fast_sort.argtypes = [_I, _SZ]
_LIB.p1_fast_sort.restype = None
_LIB.p1_af_radix_sort.argtypes = [_I, _SZ]
_LIB.p1_af_radix_sort.restype = None
_LIB.p1_radix_sort_fast.argtypes = [_I, _SZ, _I]
_LIB.p1_radix_sort_fast.restype = None
_LIB.p1_fast_is_sorted.argtypes = [_I, _SZ]
_LIB.p1_fast_is_sorted.restype = ctypes.c_int


def _arr(seq):
    return (ctypes.c_int * len(seq))(*seq)


def _as_cint_array(buf):
    """把 list/tuple 封成新的 c_int 数组；把 array('i') 视为零拷贝视图；
    已经是 c_int 数组则原样返回。"""
    if isinstance(buf, array.array):
        if buf.typecode != "i" or array.array("i").itemsize != ctypes.sizeof(ctypes.c_int):
            raise ValueError("只支持 32 位有符号的 array('i')")
        return (ctypes.c_int * len(buf)).from_buffer(buf)
    if isinstance(buf, ctypes.Array):
        return buf
    return _arr(buf)


def sort(kind, seq):
    a = _arr(seq)
    if kind == "fast":
        _LIB.p1_fast_sort(a, len(seq))
    else:
        getattr(_LIB, "p1_%s_sort" % kind)(a, len(seq))
    return list(a)


def fast_sort(seq):
    """list/tuple 进、list 出（两次批量封送）；返回升序 Python list。"""
    a = _arr(seq)
    _LIB.p1_fast_sort(a, len(seq))
    return list(a)


def sort_buffer(buf):
    """零拷贝主路径：buf 必须是 array('i')（或 c_int 数组），原地升序。

    服务端把文件批次读入常驻 array 后反复排序/写库时使用，
    排序调用本身没有逐元素封送，也不在 C 侧分配堆内存。
    """
    a = _as_cint_array(buf)
    _LIB.p1_fast_sort(a, len(buf))
    return buf


def radix_fast(seq, scratch=None):
    """LSD 256 桶基数排序（线性时间）的 list 便捷入口。

    scratch 可传入一个长度 >= len(seq) 的 c_int 数组/array('i') 视图，
    跨批复用；不传则本次调用临时分配。返回升序 Python list。
    与 fast_sort 的区别：算法为 4 趟 LSD 基数，大 n 极限吞吐更高，
    但需要一块 n 个 int 的外部工作缓冲；验收门禁默认走零堆分配的
    fast_sort / sort_buffer（AF 原地基数）。
    """
    a = _arr(seq)
    n = len(a)
    if scratch is None:
        sc = (ctypes.c_int * n)()
    else:
        sc = _as_cint_array(scratch)
    _LIB.p1_radix_sort_fast(a, n, sc)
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
