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

if array.array("i").itemsize != ctypes.sizeof(ctypes.c_int):
    raise RuntimeError("array('i') 与 c_int 宽度不一致，不能按 int32 批量封送")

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

_LIB.p1_sort_fast.argtypes = [_I, _SZ]
_LIB.p1_sort_fast.restype = None
_LIB.p1_sort_fast_is_sorted.argtypes = [_I, _SZ]
_LIB.p1_sort_fast_is_sorted.restype = ctypes.c_int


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
# 生产路径：整批排序进、整批结果出（服务端查询批数据 -> 前端）
# --------------------------------------------------------------------------

_INT_BYTES = array.array("i").itemsize


def _as_int_buffer(seq):
    """把一批整数一次性落到原生缓冲，返回 (array('i'), 是否为调用方自有数据)。

    - seq 已是 array('i')：零拷贝、只读语义（排序 helper 负责拷进工作缓冲）；
    - list/其它序列：array('i', seq) 是 C 级整块转换，一次 O(n) 搬运，
      不做逐元素 ctypes 转换。
    """
    if isinstance(seq, array.array):
        if seq.typecode != "i":
            raise TypeError("只支持 array('i')，收到 typecode=%r" % seq.typecode)
        return seq
    return array.array("i", seq)


def sort_asc(seq):
    """把一批整数按升序排好，返回整批 list（供前端）。

    整批只有两次批量封送：进（一次 array/整块搬运）+ 出（一次 list 构造），
    与 n 无关；排序本身在 C 里原地完成。输入对象不被修改。
    """
    src = _as_int_buffer(seq)
    n = len(src)
    if n < 2:
        return list(src)
    # 排序会原地改写数据；调用方的 array 不能被动，所以拷进本模块的工作缓冲。
    work = array.array("i", src)            # 封送 1：整块拷贝，C 级
    p = (ctypes.c_int * n).from_buffer(work)
    _LIB.p1_sort_fast(p, n)                 # 0 次逐元素封送
    return list(work)                       # 封送 2：整块转回 list


class BatchSorter(object):
    """服务端常驻排序器：工作缓冲跨批复用，稳态下不再产生大块分配。

    主路径 sort_buffer(buf)：数据本身就在 array('i') 里，原地排序，
    排序段零封送；返回调用方手里的同一块内存，前端分批取用。
    """

    def __init__(self, initial=0):
        self._work = array.array("i")
        self._n = 0
        if initial:
            self._reserve(initial)

    def _reserve(self, n):
        if len(self._work) < n:
            self._work.extend([0] * (n - len(self._work)))

    @property
    def capacity(self):
        return len(self._work)

    def sort_buffer(self, buf):
        """对 typecode='i' 的 array.array 原地升序排序并返回它（零额外封送）。"""
        if not isinstance(buf, array.array) or buf.typecode != "i":
            raise TypeError("sort_buffer 需要 typecode='i' 的 array.array")
        n = len(buf)
        if n < 2:
            return buf
        _LIB.p1_sort_fast((ctypes.c_int * n).from_buffer(buf), n)
        return buf

    def load(self, seq):
        """把一批整数整块装进常驻 work（封送 1），返回本批长度。"""
        src = _as_int_buffer(seq)
        n = len(src)
        self._reserve(n)
        if n:
            ctypes.memmove(self._work.buffer_info()[0],
                           src.buffer_info()[0], n * _INT_BYTES)
        self._n = n
        return n

    def sort(self):
        """排序常驻 work 里的本批数据（原地）。"""
        if self._n >= 2:
            _LIB.p1_sort_fast(
                (ctypes.c_int * self._n).from_buffer(self._work), self._n)
        return self

    def to_list(self):
        """把 work 中本批结果整块转回 list（封送 2）。"""
        return list(self._work[:self._n])

    def sort_fast(self, seq):
        """list 进 list 出：load -> 原地排序 -> to_list。"""
        self.load(seq)
        self.sort()
        return self.to_list()

    def is_sorted(self, buf=None):
        if buf is None:
            buf, n = self._work, self._n
        else:
            n = len(buf)
        if n < 2:
            return True
        return bool(_LIB.p1_sort_fast_is_sorted(
            (ctypes.c_int * n).from_buffer(buf), n))
