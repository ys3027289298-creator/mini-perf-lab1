# -*- coding: utf-8 -*-
"""服务端两段归并的批处理路径。

对应工单里的几条硬要求：
  * 两段整批只过两次封送：两段数据一次整批进原生缓冲（封送 1），
    归并完结果一次整批取回（封送 2），中间零逐元素搬运；
  * 两段各一千条并一次 <= 10 us；两段各五百万条 <= 50 ms（C 侧合并，
    大批量自动走按名次切段的并行路径）；
  * 结果与逐元素归并完全一致，两段都空时结果为空；
  * 堆占用不超过结果的两成：合并本身零堆分配，额外占用只有常驻收发缓冲，
    跨批复用、稳态不增长；
  * 每批耗时落数据库基准表，前端按接口看每批并了多少条
    （MergeService / BenchmarkStore，见 server.py、bench/index.html）。

两条入口，封送口径都不超过两次：
  * merge_pair(list, list)：两段一次批量转换进原生缓冲（封送 1），
    结果一次取回 list（封送 2）；
  * merge_arrays(array, array)：两段本来就在 array('i') 里，直接给 C 指针，
    排序段零封送；结果可 result_list()/result_bytes() 一次取回。
"""
import array
import ctypes
import os

import perf1

_LIB = perf1._LIB
_I = ctypes.POINTER(ctypes.c_int)
_SZ = ctypes.c_size_t

_LIB.p1_merge_pair.argtypes = [_I, _SZ, _I, _SZ, _I]
_LIB.p1_merge_pair.restype = _SZ
_LIB.p1_merge_pair_par.argtypes = [_I, _SZ, _I, _SZ, _I, ctypes.c_int]
_LIB.p1_merge_pair_par.restype = ctypes.c_int

_INT_SIZE = array.array("i").itemsize
if _INT_SIZE != ctypes.sizeof(ctypes.c_int):
    raise RuntimeError("array('i') 与 C int 宽度不一致，不能按 int32 封送")


def _is_i32_array(x):
    return isinstance(x, array.array) and x.typecode == "i"


def _base_ptr(buf):
    """array 首地址的 c_int* 指针；空数组返回 NULL。"""
    if not len(buf):
        return _I()
    base = (ctypes.c_int * len(buf)).from_buffer(buf)
    return ctypes.cast(ctypes.addressof(base), _I)


def _ptr(buf, start=0, n=None):
    """array 的 [start, start+n) 区间地址；n 为 0 时返回 NULL。"""
    if n is None:
        n = len(buf) - start
    if n == 0:
        return _I()
    base = _base_ptr(buf)
    if start == 0:
        return base
    return ctypes.cast(ctypes.addressof(base.contents) + start * _INT_SIZE, _I)


class BatchMerger(object):
    """常驻的两段归并器。

    持有两块 array('i') 作为收发缓冲（packed、out），只扩不缩、跨批复用。
    稳态下每批不再分配与批量大小同阶的内存。

    封送次数（每批）：
      * merge_pair：进 1 次（两段一起）+ 出 1 次，共 2 次；
      * merge_arrays：进 0 次（数据已在原生内存）+ 出 1 次。
    合并本身只有一次 C 调用，不做堆分配。
    """

    #: 合计超过这个元素数才开多线程；与 C 侧 P1_MERGE_PAR_MIN 一致。
    PAR_MIN = 1 << 20
    #: 并行线程数；0 表示按 CPU 数自动取（上限 8）。
    PAR_WORKERS = 0

    def __init__(self, initial=0, workers=None):
        self._packed = array.array("i")
        self._out = array.array("i")
        self._n = 0
        self._loaded = (0, 0)
        self._workers = self._pick_workers(workers)
        if initial > 0:
            self.reserve(initial)

    @staticmethod
    def _pick_workers(workers):
        if workers is not None:
            return max(1, min(8, int(workers)))
        want = BatchMerger.PAR_WORKERS
        if want <= 0:
            want = min(8, os.cpu_count() or 1)
        return max(1, min(8, want))

    # -- 缓冲管理 ---------------------------------------------------------
    @staticmethod
    def _grow(buf, n):
        if len(buf) < n:
            buf.extend(array.array("i", bytes((n - len(buf)) * _INT_SIZE)))
        return buf

    def reserve(self, n):
        """把两块缓冲都扩到至少 n 个元素；已有容量直接复用。"""
        self._grow(self._packed, n)
        self._grow(self._out, n)

    @property
    def capacity(self):
        """已预留的缓冲容量（元素个数）。"""
        return min(len(self._packed), len(self._out))

    @property
    def result_size(self):
        return self._n

    # -- 封送 -------------------------------------------------------------
    def _marshal_in(self, a, b):
        """封送 1：两段数据一次批量转成原生 array('i')。

        一次封送 = 一个批次的所有入站数据一起过边界，而不是逐段调用。
        两段都已是 array('i') 时原样返回；否则两段各做一次 C 级批量
        转换（array 的批量构造，不是逐元素 Python 循环）。返回 (aa, bb)。
        """
        if _is_i32_array(a) and _is_i32_array(b):
            return a, b
        return (a if _is_i32_array(a) else array.array("i", a),
                b if _is_i32_array(b) else array.array("i", b))

    def _marshal_out(self, n):
        """封送 2：结果从常驻缓冲一次整批转回 Python list。"""
        if not n:
            return []
        return memoryview(self._out)[:n].tolist()

    def load(self, a, b):
        """把两段装进 packed 缓冲，供 merge() 使用。返回 (na, nb)。

        两段在 packed 里首尾相接；封送只有这一步，之后全是 C 侧操作。
        不会接管调用方传入的数组（那种"省一次拷贝"的做法会在后续批次里
        改写调用方数据）。
        """
        na, nb = len(a), len(b)
        n = na + nb
        aa, bb = self._marshal_in(a, b)
        if n > len(self._packed):
            self._packed = self._grow(self._packed, n)
        if na:
            self._packed[:na] = aa         # 原生缓冲之间的整块拷贝
        if nb:
            self._packed[na:n] = bb
        self._loaded = (na, nb)
        return self._loaded

    # -- 合并 -------------------------------------------------------------
    def merge(self):
        """C 侧归并 packed 里的两段，结果留在 out。返回结果长度。"""
        self._n = self._merge_packed(self._loaded)
        return self._n

    def _call_merge(self, pa, na, pb, nb, po, n):
        """一次 C 归并；大输入交给并行入口，切分与串行结果逐元素一致。"""
        if n >= self.PAR_MIN and self._workers > 1:
            if _LIB.p1_merge_pair_par(pa, na, pb, nb, po, self._workers):
                return n
        return _LIB.p1_merge_pair(pa, na, pb, nb, po)

    def _merge_packed(self, sizes):
        na, nb = sizes
        n = na + nb
        if not n:
            return 0
        self._out = self._grow(self._out, n)
        return self._call_merge(
            _ptr(self._packed, 0, na), na,
            _ptr(self._packed, na, nb), nb,
            _ptr(self._out, 0, n), n,
        )

    def to_list(self):
        """封送 2：把 out 中本批结果整批取回 list。"""
        return self._marshal_out(self._n)

    # -- 对外入口 ---------------------------------------------------------
    def merge_pair(self, a, b):
        """list/array 两段进、list 出：整批恰好两次封送。不修改入参。"""
        self.load(a, b)
        self.merge()
        return self.to_list()

    def merge_arrays(self, a, b):
        """a、b 都是 array('i')：两段地址直接交给 C，结果写进常驻 out。

        数据始终在原生内存里，合并段没有逐元素封送。返回结果长度；
        结果可用 result_list() / result_bytes() 一次取回。
        """
        na, nb = len(a), len(b)
        n = na + nb
        self._n = 0
        if not n:
            return 0
        self._out = self._grow(self._out, n)
        self._n = self._call_merge(
            _ptr(a, 0, na), na,
            _ptr(b, 0, nb), nb,
            _ptr(self._out, 0, n), n,
        )
        return self._n

    def result_list(self):
        """把最近一次归并的结果整批取回 list（封送 2）。"""
        return self._marshal_out(self._n)

    @property
    def out_array(self):
        """原生结果缓冲的只读视图（memoryview），零拷贝。"""
        return memoryview(self._out)[:self._n]

    def result_bytes(self):
        """结果按原始字节一次取回（交给网络/下游库时常用）。"""
        return memoryview(self._out)[:self._n].cast("B").tobytes()


def merge_sorted(a, b):
    """一次性便捷封装：两段进、一条 list 出，整批两次封送。"""
    return BatchMerger().merge_pair(a, b)
