# -*- coding: utf-8 -*-
"""ctypes 绑定：把 C 里的 20 个例程接出来。

旧接口保持逐条封送（每条各过一次封送），仅作基线对比；
批处理路径请用 BatchSplitter / split()。
"""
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
# 快分割：批处理路径，整批两次封送，无分支原地分割
# --------------------------------------------------------------------------

class _PartRow(ctypes.Structure):
    _fields_ = [("data", _I), ("n", _SZ), ("pivot", ctypes.c_int)]


# 一次调用的签名用原生地址（c_void_p）而不是 c_int*：buffer_info() 直接给地址，
# 省掉每次调用 ctypes.cast 建对象的开销（实测约 0.4µs/次，占 2k 分割的很大一块）。
_PARTITION_FAST_RAW = _LIB.p1_partition_fast
_PARTITION_FAST_RAW.argtypes = [ctypes.c_void_p, _SZ, ctypes.c_int]
_PARTITION_FAST_RAW.restype = _SZ
_LIB.p1_partition_rows.argtypes = [ctypes.POINTER(_PartRow), _SZ,
                                   ctypes.POINTER(_SZ)]
_LIB.p1_partition_rows.restype = _SZ

_libc = ctypes.CDLL(None)
_libc.memcpy.argtypes = [ctypes.c_void_p, ctypes.c_void_p, _SZ]
_libc.memcpy.restype = ctypes.c_void_p
_INT_BYTES = ctypes.sizeof(ctypes.c_int)


def _split_at(addr, n, pivot):
    """按原生地址原地分割一块 int 缓冲；返回小于 pivot 的个数。"""
    if not (-2**31 <= pivot < 2**31):
        raise OverflowError("pivot 超出 C int 范围: %r" % (pivot,))
    return _PARTITION_FAST_RAW(addr, n, pivot)


def count_less(seq, pivot):
    """计数器基线：逐个判断 a[i] < pivot 并累加，返回计数。

    与 BatchSplitter 返回的 nless 对比，验证"个数与逐个判断一致"。
    这条路径故意每元素过一次来判断（用 array 的批量比较），
    业务上仅作对拍基准，不要放进热路径。
    """
    src = seq if isinstance(seq, array.array) and seq.typecode == "i" \
        else array.array("i", seq)
    return sum(1 for v in src if v < pivot)


class BatchSplitter(object):
    """服务端批处理用的常驻快分割器。

    数据在原生缓冲里原地分割：整批只有进出两次封送，分割段本身
    不做逐元素转换。缓冲按需增长、只扩不缩，稳态每批不分配大块内存。

    四条路径：
      1. split_buffer(buf, pivot)：buf 是 array('i')，原地分割，零封送（主路径）。
      2. split_bytes(data, pivot)：bytes 进、两半 bytes 出，整批两次批量封送
         （服务端批处理的真实形态：负载就是一串字节，不必拆成 Python int）。
      3. load(seq) + split(pivot) + to_arrays(nless)：一次批量进，
         结果两半留在原生内存（服务端内部消费时用）。
      4. split_fast(seq, pivot)：list 进、两半 list 出，恰好两次批量封送。

    分割结果与逐条判断一致：前一半全部 < pivot，后一半全部 >= pivot，
    返回小于 pivot 的个数与逐个判断 a[i] < pivot 的计数相同。
    两半内部不保证保持原相对顺序（需求只要求分对、分快）。
    """

    def __init__(self, initial=0):
        self._work = array.array("i")
        self._n = 0
        self._marshal_count = 0
        self._reserve(initial)

    def reset_marshal_count(self):
        """清零批量封送计数（调试/验收用）。"""
        self._marshal_count = 0

    @property
    def marshal_count(self):
        """上批数据跨越 Python/C 边界的**批量**转换次数。

        记的是"整块 n 个元素一次转换"，不是逐元素个数：
          * list -> 原生：array('i', seq) 记 1 次；
          * 原生 -> list：tolist() 记 1 次；
          * 原生缓冲之间的 memcpy（数据本就在 C 侧）不算封送。
        所以 list 进、两半 list 出恰好 2 次；array 进、两半 list 出是 1 次。
        """
        return self._marshal_count

    def _reserve(self, n):
        if len(self._work) < n:
            # 用 bytes 一次性扩到 n，避免 Python 层的逐元素构造
            self._work.frombytes(bytes(_INT_BYTES * (n - len(self._work))))

    def split_buffer(self, buf, pivot):
        """原地分割 typecode='i' 的 array.array，返回小于 pivot 的个数。

        零封送、不分配；nless 由 C 返回，不做逐元素比较。
        """
        if not isinstance(buf, array.array) or buf.typecode != "i":
            raise TypeError("split_buffer 需要 typecode='i' 的 array.array")
        return _split_at(buf.buffer_info()[0], len(buf), pivot)

    def load(self, seq):
        """把一批整数做单次批量封送，装入常驻 work 缓冲；返回 n。

        seq 是 array('i') 时只做一次 memcpy（数据已在原生内存，不算封送）；
        是 list 时 array 构造本身就是一次 C 级批量转换（不逐元素过 ctypes）。
        """
        if isinstance(seq, array.array) and seq.typecode == "i":
            src = seq
        else:
            src = array.array("i", seq)      # 封送：批量 Python -> 原生
            self._marshal_count += 1
        self._reserve(len(src))
        if src:
            _libc.memcpy(self._work.buffer_info()[0], src.buffer_info()[0],
                         len(src) * _INT_BYTES)
        self._n = len(src)
        return self._n

    def split(self, pivot):
        """对常驻 work 原地分割；返回小于 pivot 的个数。"""
        return _split_at(self._work.buffer_info()[0], self._n, pivot)

    def to_lists(self, nless):
        """第二次封送：整块 array -> list 一次，再按分割点切两半。

        先 tolist 再切，是为了让"出"只发生一次批量转换；切 list 只是
        复制指针，不再逐元素过 C 边界。
        """
        out = self._work[:self._n].tolist()  # 封送：批量 原生 -> Python
        self._marshal_count += 1
        return out[:nless], out[nless:]

    def to_arrays(self, nless):
        """同 to_lists，但两半仍是原生 array（无 C->Python 逐元素转换）。"""
        return self._work[:nless], self._work[nless:self._n]

    def split_fast(self, seq, pivot):
        """list 进、两半 list 出：load（封送 1）-> split（C）-> to_lists（封送 2）。"""
        self.load(seq)
        return self.to_lists(self.split(pivot))

    # ---- 二进制负载路径：服务端批处理的实际形态 ----
    # 网络/RPC 收到的是 bytes 或 bytearray，不需要经过 Python int 对象。
    # 全程只有两次批量字节搬运（进一次、出一次），中间是原地 C 分割。
    def load_bytes(self, data):
        """把一块字节（n*4 字节的 int32 小端）装进常驻 work 缓冲，返回 n。

        memcpy 直接把字节搬进 work，省掉"先 frombytes 建临时 array 再拷贝"
        这一次多余搬运；数据仍在 C 侧，算作一次批量封送。
        """
        if isinstance(data, bytes):
            src, nbytes = data, len(data)
        elif isinstance(data, (bytearray, memoryview)):
            src, nbytes = data, len(data)
        else:
            raise TypeError("load_bytes 需要 bytes/bytearray/memoryview")
        if nbytes % _INT_BYTES:
            raise ValueError("字节数必须是 %d 的整数倍" % _INT_BYTES)
        n = nbytes // _INT_BYTES
        self._reserve(n)
        if n:
            # 取底层地址交给 memcpy：bytes 可直接当源；bytearray/memoryview
            # 用 ctypes 取地址，不必再复制一份临时 bytes。
            if isinstance(data, bytes):
                src_addr = data
            elif isinstance(data, bytearray):
                src_addr = ctypes.addressof(ctypes.c_char.from_buffer(data))
            else:
                # memoryview：没有稳定的 offset 接口，退回一次批量 bytes 拷贝，
                # 仍是整块搬运，不是逐元素转换。
                src_addr = bytes(data)
            _libc.memcpy(self._work.buffer_info()[0], src_addr, nbytes)
        self._marshal_count += 1            # 封送 1：整块字节 -> 原生缓冲
        self._n = n
        return n

    def to_bytes(self, nless):
        """第二次封送：整块原生 int -> 字节，再按分割点切两段返回。"""
        raw = self._work[:self._n].tobytes()   # 封送 2：批量 原生 -> 字节
        self._marshal_count += 1
        cut = nless * _INT_BYTES
        return raw[:cut], raw[cut:]

    def split_bytes(self, data, pivot):
        """bytes 进、两半 bytes 出：恰好两次批量封送，中间原地分割。

        这是服务端批处理路径推荐的接口：入站负载本来就是一串字节，
        不必先拆成 Python int 再重新打包。
        """
        self.load_bytes(data)
        return self.to_bytes(self.split(pivot))

    def split_rows(self, rows):
        """多行一批：rows 为 [(array('i'), pivot), ...]。

        每行必须是 typecode='i' 的 array.array：只有这种行能真正原地修改。
        传 list 等其它类型会报 TypeError，而不是悄悄改一份临时副本、把
        调用方原本的数据留在原地（那样等于没分）。
        整批只跨一次 C 边界（p1_partition_rows），返回每行小于 pivot 的个数。
        """
        m = len(rows)
        parts = (_PartRow * m)()
        for r, (buf, pivot) in enumerate(rows):
            if not isinstance(buf, array.array) or buf.typecode != "i":
                raise TypeError("split_rows 的每一行都要是 typecode='i' 的 array.array")
            if not (-2**31 <= pivot < 2**31):
                raise OverflowError("pivot 超出 C int 范围: %r" % (pivot,))
            parts[r].data = ctypes.cast(buf.buffer_info()[0], _I)
            parts[r].n = len(buf)
            parts[r].pivot = pivot
        nless = (_SZ * m)()
        _LIB.p1_partition_rows(parts, m, nless)
        return [nless[r] for r in range(m)]


def split(seq, pivot):
    """一次性便捷封装：返回 (less, ge)，与逐个 a < pivot 判断分成两半一致。"""
    return BatchSplitter().split_fast(seq, pivot)
