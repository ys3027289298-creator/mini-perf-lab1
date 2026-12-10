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

# ---- 工程级快速排序（LSD 基数 + 有界分块 + 原地归并） ----
_LIB.p1_sort_fast.argtypes = [_I, _SZ]
_LIB.p1_sort_fast.restype = None
_LIB.p1_sort_fast_with.argtypes = [_I, _SZ, _I, _SZ]
_LIB.p1_sort_fast_with.restype = None
_LIB.p1_sort_fast_is_sorted.argtypes = [_I, _SZ]
_LIB.p1_sort_fast_is_sorted.restype = ctypes.c_int
_SORT_FAST_SCRATCH_CAP = 80000      # 与 include/perf1_sort_fast.h 保持一致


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


# --------------------------------------------------------------------------
# 工程级快速排序：整批一次 C 调用，array('i') 走零拷贝，工作缓冲跨批复用
# --------------------------------------------------------------------------

import array as _array

# 统计整批接口跨越 Python/C 边界的次数：一次 C 调用 = 进、出各一次封送。
_marshal_calls = 0


def marshal_call_count():
    """返回快速排序自上次 reset 以来触发的 C 调用次数。"""
    return _marshal_calls


def reset_marshal_count():
    global _marshal_calls
    _marshal_calls = 0


def _as_cint_buffer(seq):
    """把入参变成指向连续 C int 的 ctypes 数组；array('i') 零拷贝。"""
    if isinstance(seq, _array.array):
        if seq.typecode != "i":
            raise TypeError("零拷贝仅支持 array('i')（C int），收到 typecode=%r"
                            % seq.typecode)
        return (ctypes.c_int * len(seq)).from_buffer(seq)
    return _arr(seq)


def sort_fast(seq):
    """
    list/序列进、list 出的便捷封装：整批只做一次 C 排序调用
    （进、出各一次封送）。返回新的升序列表，不修改入参顺序。
    """
    global _marshal_calls
    n = len(seq)
    if n < 2:
        return list(seq)
    a = _as_cint_buffer(seq)
    _LIB.p1_sort_fast(a, n)
    _marshal_calls += 1
    return list(a)


def sort_buffer_fast(buf):
    """
    对 typecode='i' 的 array.array 原地升序排序并返回它。

    数据已在原生内存：无逐元素封送、无 Python 侧复制，只把指针交给 C。
    要求 buf 可写（from_buffer 需要可写缓冲）。
    """
    global _marshal_calls
    if not isinstance(buf, _array.array) or buf.typecode != "i":
        raise TypeError("sort_buffer_fast 需要可写的 array('i')")
    n = len(buf)
    if n >= 2:
        a = (ctypes.c_int * n).from_buffer(buf)
        _LIB.p1_sort_fast(a, n)
        _marshal_calls += 1
    return buf


class FastSorter(object):
    """
    常驻工作缓冲的批处理排序器，服务端热路径用：

      * scratch 只在容量不足时增长、只扩不缩，稳态下每批零大块分配；
      * sort_buffer(buf) 对常驻 array 原地排序，纯 C 调用、无封送转换；
      * 工作缓冲上限 SORT_FAST_SCRATCH_CAP 个 int（约 312 KiB），
        超过该规模的批次由 C 侧分块 + 原地归并处理，原生堆峰值有界。
    """

    def __init__(self, initial=0):
        self._scratch = _array.array("i")
        self._cap = 0
        if initial:
            self._reserve(initial)

    def _reserve(self, n):
        need = min(n, _SORT_FAST_SCRATCH_CAP)
        if self._cap < need:
            self._scratch.extend([0] * (need - self._cap))
            self._cap = need

    def sort_buffer(self, buf):
        if not isinstance(buf, _array.array) or buf.typecode != "i":
            raise TypeError("sort_buffer 需要可写的 array('i')")
        n = len(buf)
        if n < 2:
            return buf
        self._reserve(n)
        a = (ctypes.c_int * n).from_buffer(buf)
        sp = (ctypes.c_int * self._cap).from_buffer(self._scratch)
        _LIB.p1_sort_fast_with(a, n, sp, self._cap)
        return buf

    def sort(self, seq):
        """整批进、整批出：返回升序 list（一次 C 调用）。"""
        n = len(seq)
        if n < 2:
            return list(seq)
        self._reserve(n)
        a = _as_cint_buffer(seq)
        sp = (ctypes.c_int * self._cap).from_buffer(self._scratch)
        _LIB.p1_sort_fast_with(a, n, sp, self._cap)
        return list(a)

    def is_sorted(self, buf):
        if not isinstance(buf, _array.array) or buf.typecode != "i":
            raise TypeError("is_sorted 需要 array('i')")
        n = len(buf)
        if n < 2:
            return True
        a = (ctypes.c_int * n).from_buffer(buf)
        return bool(_LIB.p1_sort_fast_is_sorted(a, n))
