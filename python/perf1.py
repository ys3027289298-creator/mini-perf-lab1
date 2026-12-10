# -*- coding: utf-8 -*-
"""ctypes 绑定：把 C 里的例程接出来。

包含两代接口：
  * 旧的逐条封送接口（sort/search/...），保留用于基线对比，不要在热路径上用；
  * 批量接口 BatchSorter + sort_fast：整批只做 C 级批量封送，
    常驻缓冲跨批复用，不在每批里做大块分配。
"""
import array
import ctypes
import os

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

# 工程级快排的签名
_LIB.p1_introsort.argtypes = [_I, _SZ]
_LIB.p1_introsort.restype = None
_LIB.p1_radix_sort_fast.argtypes = [_I, _SZ, _I]
_LIB.p1_radix_sort_fast.restype = None
_LIB.p1_fast_is_sorted.argtypes = [_I, _SZ]
_LIB.p1_fast_is_sorted.restype = ctypes.c_int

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


# --------------------------------------------------------------------------
# 旧的逐条封送接口（基线用，热路径勿用）
# --------------------------------------------------------------------------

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
# 批量接口：整批最多两次 C 级封送，缓冲跨批复用
# --------------------------------------------------------------------------

_INT_SIZE = array.array("i").itemsize  # 本机 C int 宽度（标准平台为 4）

# libc 的 memmove：用于在两块原生缓冲之间做单次 C 级批量搬运（不进 Python 对象）
_libc = ctypes.CDLL(None)
_libc.memmove.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
_libc.memmove.restype = ctypes.c_void_p


class BatchSorter(object):
    """服务端批处理用的常驻排序器。

    持有两块可跨批复用的原生内存：
      * work    ：当前批次的数据缓冲（常驻）；
      * scratch ：radix 的工作缓冲（introsort 不需要，零堆分配）。
    缓冲按需增长、只扩不缩；容量一旦够大，稳态下每批不触发任何大块分配，
    峰值原生内存 <= 2 * n * sizeof(int)（work + scratch 各 n）。

    三条路径，按封送次数从少到多：
      1. sort_buffer(buf)：buf 是 array('i')，原地排序，零额外封送、零分配（主路径）。
      2. load(seq) + sort()：一次 C 级批量封送进常驻 work，原地排，结果留在 work。
      3. sort_fast(seq)：批量进 + 批量出，整批恰好两次封送，返回 list（便捷路径）。
    """

    def __init__(self, algorithm="radix", initial=0):
        if algorithm not in ("radix", "introsort"):
            raise ValueError("algorithm 必须是 'radix' 或 'introsort'")
        self._algo = algorithm
        self._work = array.array("i")
        self._scratch = array.array("i")
        self._n = 0
        if initial:
            self._reserve(initial)

    def _reserve(self, n):
        """把两块缓冲扩到至少能装 n 个 int；只在容量不足时增长（复用旧容量）。"""
        if len(self._work) < n:
            self._work.extend([0] * (n - len(self._work)))
        if self._algo == "radix" and len(self._scratch) < n:
            self._scratch.extend([0] * (n - len(self._scratch)))

    @property
    def algorithm(self):
        return self._algo

    @property
    def capacity(self):
        return len(self._work)

    @property
    def work(self):
        """当前批次的原生结果缓冲（视图，长度为本批 n）。"""
        return self._work[:self._n]

    def _ptr(self, buf):
        return (ctypes.c_int * len(buf)).from_buffer(buf)

    def _call(self, ptr, n):
        if self._algo == "radix":
            sp = (ctypes.c_int * len(self._scratch)).from_buffer(self._scratch)
            _LIB.p1_radix_sort_fast(ptr, n, sp)
        else:
            _LIB.p1_introsort(ptr, n)

    def sort_buffer(self, buf):
        """对 typecode='i' 的 array.array 原地升序排序并返回它。

        数据已在原生内存：无逐元素封送、无分配，只把指针交给 C。
        纯函数式原地操作，同一份数据排两次结果相同。
        """
        if not isinstance(buf, array.array) or buf.typecode != "i":
            raise TypeError("sort_buffer 需要 typecode='i' 的 array.array")
        n = len(buf)
        if n < 2:
            return buf
        if self._algo == "radix" and len(self._scratch) < n:
            self._reserve(n)
        self._call(self._ptr(buf), n)
        return buf

    def load(self, seq):
        """把一批整数做单次 C 级批量封送，装入常驻 work 缓冲。

        - seq 是 array('i')：memmove 整块搬运（复用缓冲，无 Python 逐元素转换）；
        - seq 是 list/其它可迭代：array 的 C 级批量构造后整块 memmove 进 work。
        返回本批长度 n。容量足够时不产生大块分配。
        """
        if isinstance(seq, array.array) and seq.typecode == "i":
            src = seq
            owned = False
        else:
            src = array.array("i", seq)  # 第一次封送：批量 Python->原生
            owned = True
        n = len(src)
        self._reserve(n)
        if n:
            _libc.memmove(self._work.buffer_info()[0],
                          src.buffer_info()[0], n * _INT_SIZE)
        self._n = n
        if owned:
            del src
        return n

    def sort(self):
        """对常驻 work 里本批数据原地排序，结果仍在 work（见 .work / to_list）。"""
        n = self._n
        if n >= 2:
            self._call(self._ptr(self._work), n)
        return self

    def to_list(self):
        """第二次封送：把 work 中本批结果批量转回 Python list。"""
        return list(self._work[:self._n])

    def sort_fast(self, seq):
        """list 进 list 出：load（封送 1）-> 原地排序 -> to_list（封送 2）。"""
        self.load(seq)
        self.sort()
        return self.to_list()

    def is_sorted(self, buf=None):
        if buf is None:
            buf = self._work
            n = self._n
        else:
            n = len(buf)
        if n < 2:
            return True
        return bool(_LIB.p1_fast_is_sorted(self._ptr(buf), n))


def sort_fast(seq, algorithm="radix"):
    """模块级一次性便捷封装（内部仍走批量两次封送）。
    服务端批处理请复用同一个 BatchSorter 实例以复用缓冲。"""
    return BatchSorter(algorithm=algorithm).sort_fast(seq)
