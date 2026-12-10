# -*- coding: utf-8 -*-
"""ctypes 绑定：把 C 里的例程接出来。

去重有两套入口：
  dedup(seq, kind=...)   基线慢实现，list 进出，逐元素构造封送
  dedup_fast(seq)        Swiss 表 O(n)，buffer 协议零拷贝，整批 1 次 FFI
  DedupSession           复用同一张哈希表的热路径会话
"""
import array as _array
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


# ---- 快速去重：整批两次封送（输入视图一次、输出批量一次），FFI 只过一次 ----

_LIB.p1_dedup_fast.argtypes = [_I, _SZ, _I]
_LIB.p1_dedup_fast.restype = _SZ
_LIB.p1_dedup_table_new.argtypes = [_SZ]
_LIB.p1_dedup_table_new.restype = ctypes.c_void_p
_LIB.p1_dedup_table_reset.argtypes = [ctypes.c_void_p]
_LIB.p1_dedup_table_reset.restype = None
_LIB.p1_dedup_table_run.argtypes = [ctypes.c_void_p, _I, _SZ, _I]
_LIB.p1_dedup_table_run.restype = _SZ
_LIB.p1_dedup_table_free.argtypes = [ctypes.c_void_p]
_LIB.p1_dedup_table_free.restype = None
_LIB.p1_dedup_table_bytes.argtypes = [ctypes.c_void_p]
_LIB.p1_dedup_table_bytes.restype = _SZ
_LIB.p1_dedup_table_capacity.argtypes = [ctypes.c_void_p]
_LIB.p1_dedup_table_capacity.restype = _SZ


def _as_i32_buffer(seq):
    """返回底层就是连续 C int 的对象；否则一次性批量拷成 array('i')。"""
    if isinstance(seq, _array.array) and seq.typecode == "i":
        return seq
    if isinstance(seq, ctypes.Array) and seq._type_ is ctypes.c_int:
        return seq
    if isinstance(seq, (bytes, bytearray)) and len(seq) % 4 == 0:
        return _array.array("i").frombytes(bytes(seq))
    return _array.array("i", seq)


def _i32_view(buf):
    """零拷贝视图：不产生逐元素封送。"""
    if isinstance(buf, ctypes.Array):
        return buf
    return (ctypes.c_int * len(buf)).from_buffer(buf)


class DedupResult(object):
    """去重结果的零拷贝视图，直接落在 C 写出的缓冲上，不做逐元素转换。

    像只读序列一样用：len(r)、r[i]、iter(r)、r == list、list(r)、
    bytes/array 互转（buffer 协议）。要落地成 Python list 再显式 r.to_list()。
    """

    __slots__ = ("_buf", "_n")

    def __init__(self, buf, n):
        self._buf = buf          # ctypes c_int 数组（底层内存由本对象持有或会话复用）
        self._n = n

    def __len__(self):
        return self._n

    def __bool__(self):
        return self._n > 0

    def __hash__(self):
        # 视图底层内存可被会话后续 run 复用，不是稳定值，禁止当 dict 键/集合元素
        raise TypeError("DedupResult is a mutable view and is not hashable; "
                        "call to_list() first")

    def __getitem__(self, i):
        if isinstance(i, slice):
            return self._buf[:self._n][i]
        if i < 0:
            i += self._n
        if not 0 <= i < self._n:
            raise IndexError("DedupResult index out of range")
        return self._buf[i]

    def __iter__(self):
        buf, n = self._buf, self._n
        for i in range(n):
            yield buf[i]

    def __eq__(self, other):
        if len(other) != self._n:
            return False
        return all(x == y for x, y in zip(self, other))

    def __ne__(self, other):
        return not self.__eq__(other)

    def __repr__(self):
        return "DedupResult(%s)" % list(self)

    def to_list(self):
        """显式拷贝成 Python list（热路径不调用就不付这个代价）。"""
        return self._buf[:self._n]

    def to_array(self):
        """显式拷贝成 array('i')。"""
        return _array.array("i", self._buf[:self._n])

    @property
    def buffer(self):
        """底层 ctypes 缓冲，供落库等场景按原始字节零拷贝读取。

        注意缓冲可能比结果大（会话复用、按容量分配），有效长度一律以
        len(result) 为准；取原始字节用 memoryview(r.buffer)[:len(r)*4]。
        """
        return self._buf


_EMPTY_RESULT = DedupResult((ctypes.c_int * 0)(), 0)


def dedup_fast(seq):
    """稳定去重，保留首次出现顺序。返回零拷贝 DedupResult。

    整批仅 1 次 FFI：输入零拷贝视图（封送 1）、输出整批缓冲（封送 2）。
    输入是连续 int 缓冲（array('i')/ctypes）时全程零拷贝；普通 list 会
    批量转成一次 array（单次批量封送，不是逐元素调用 C）。
    """
    buf = _as_i32_buffer(seq)
    n = len(buf)
    if n == 0:
        return _EMPTY_RESULT
    inp = _i32_view(buf)
    out = (ctypes.c_int * n)()                       # 输出缓冲，整批一次封送
    m = _LIB.p1_dedup_fast(inp, n, out)             # 整批只此一次 FFI
    return DedupResult(out, m)


class DedupSession(object):
    """服务端热路径：哈希表与输出缓冲都只建一次，批间 reset，零 malloc。

    用法：
        sess = DedupSession(cap_hint=2000)
        result, removed = sess.run(batch)   # result 为零拷贝 DedupResult
                                             # removed 为本批去掉的条数
    返回的 result 在下一次 run 后失效（缓冲被复用）；要留存请 to_list()。
    """

    def __init__(self, cap_hint=0):
        self._handle = _LIB.p1_dedup_table_new(cap_hint)
        if not self._handle:
            raise MemoryError("p1_dedup_table_new 失败")
        self._cap = max(int(cap_hint), 16)
        self._out = (ctypes.c_int * self._cap)()
        # 缓存上一个输入缓冲的零拷贝视图：同型批反复进来时省掉 from_buffer
        self._last_buf = None
        self._last_view = None

    def run(self, seq):
        # 快路径：连续 int 缓冲直接拿视图，避免通用转换的多重 isinstance
        if type(seq) is _array.array and seq.typecode == "i":
            buf = seq
        elif isinstance(seq, ctypes.Array) and seq._type_ is ctypes.c_int:
            buf = seq
        else:
            buf = _as_i32_buffer(seq)
        n = len(buf)
        if n == 0:
            return _EMPTY_RESULT, 0
        if n > self._cap:
            self._cap = n
            self._out = (ctypes.c_int * self._cap)()
        if buf is self._last_buf:
            inp = self._last_view          # 同一缓冲，视图可直接复用
        else:
            inp = buf if isinstance(buf, ctypes.Array) else \
                (ctypes.c_int * n).from_buffer(buf)
            self._last_buf, self._last_view = buf, inp
        # GIL 保证这两次 ctypes 调用整体原子，无需额外加锁
        _LIB.p1_dedup_table_reset(self._handle)
        m = _LIB.p1_dedup_table_run(self._handle, inp, n, self._out)
        return DedupResult(self._out, m), n - m

    def bytes(self):
        """哈希表自身的堆占用（ctrl + keys），不含输出缓冲。"""
        return _LIB.p1_dedup_table_bytes(self._handle)

    def capacity(self):
        return _LIB.p1_dedup_table_capacity(self._handle)

    def close(self):
        if getattr(self, "_handle", None):
            _LIB.p1_dedup_table_free(self._handle)
            self._handle = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass
