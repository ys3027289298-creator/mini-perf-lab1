# -*- coding: utf-8 -*-
"""ctypes 绑定：把 C 里的例程接出来。

两代洗牌接口：
  * ``p1_shuffle``（旧）：事故形态的朴素基线，每位置在整个 [0,n) 取步，
    仅用于对照/剖析，不要在服务端采样路径上使用；
  * ``p1_shuffle_fast``（新）：固定 SplitMix64 + Fisher-Yates，
    同种子跨运行/跨机器逐元素可复现，是服务端采样路径的唯一实现。

批量接口 ``BatchShuffler`` 与模块级 ``shuffle`` 保证两千条整批只做
进/出两次批量封送，热路径缓冲跨批复用。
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
# 确定性洗牌核心（跨机器/跨进程同种子同结果），服务端采样路径使用
_LIB.p1_shuffle_fast.argtypes = [_I, _SZ, ctypes.c_uint64]
_LIB.p1_shuffle_fast.restype = None
_LIB.p1_shuffle_fast_u64.argtypes = [
    ctypes.POINTER(ctypes.c_uint64), _SZ, ctypes.c_uint64]
_LIB.p1_shuffle_fast_u64.restype = None
_LIB.p1_shuffle_perm.argtypes = [ctypes.POINTER(_SZ), _SZ, ctypes.c_uint64]
_LIB.p1_shuffle_perm.restype = None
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
# 确定性批量洗牌：两千条整批只过两次批量封送，常驻缓冲跨批复用
# --------------------------------------------------------------------------

MASK64 = (1 << 64) - 1
_INT_SIZE = array.array("i").itemsize  # 标准平台即 4，与 C 的 int 一致

# libc memmove：两块原生缓冲之间的单次 C 级整块搬运（不经过 Python 逐元素对象）
_libc = ctypes.CDLL(None)
_libc.memmove.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
_libc.memmove.restype = ctypes.c_void_p


def normalize_seed(seed):
    """把任意 Python int 归一到 C uint64 种子域。"""
    return int(seed) & MASK64


class BatchShuffler(object):
    """服务端采样路径常驻的确定性洗牌器。

    持有一块跨批复用、只扩不缩的原生 ``array('i')`` work 缓冲。三条路径：

    1. ``shuffle_buffer(buf, seed)``：buf 已是 ``array('i')`` 原生数据，
       原地洗牌并返回同一对象；洗牌段 0 次额外封送、0 次堆分配（主路径）。
    2. ``load(seq)`` + ``shuffle(seed)`` + ``to_list()``：
       入站一次批量封送进 work、出站一次批量封送回 list，整批恰好两次。
    3. ``shuffle_fast(seq, seed)``：list 进 list 出的便捷封装，等价于路径 2。

    所有路径都调用同一个 C 核心 ``p1_shuffle_fast``（固定 SplitMix64 +
    Fisher-Yates）：同一 seed 与同一批输入，无论跑多少次、在哪台机器，
    结果逐元素相同。
    """

    def __init__(self, initial=0):
        self._work = array.array("i")
        self._n = 0
        if initial:
            self._reserve(initial)

    def _reserve(self, n):
        """容量不足时才扩容（只扩不缩），稳态下每批不产生大块分配。"""
        if len(self._work) < n:
            self._work.extend([0] * (n - len(self._work)))

    @property
    def capacity(self):
        return len(self._work)

    @property
    def work(self):
        """当前批次结果的 array 视图（长度为本批 n）。"""
        return self._work[:self._n]

    @staticmethod
    def _ptr(buf):
        return (ctypes.c_int * len(buf)).from_buffer(buf)

    def _call_fast(self, ptr, n, seed64):
        # 走模块全局 _LIB 的属性查找：测试可在 _LIB 上装计数探针。
        _LIB.p1_shuffle_fast(ptr, n, seed64)

    def shuffle_buffer(self, buf, seed):
        """对 typecode='i' 的 array.array 原地确定性洗牌，返回同一个 buf。"""
        if not isinstance(buf, array.array) or buf.typecode != "i":
            raise TypeError("shuffle_buffer 需要 typecode='i' 的 array.array")
        n = len(buf)
        if n < 2:
            return buf  # n==1 唯一元素不变；n==0 直接返回
        self._call_fast(self._ptr(buf), n, normalize_seed(seed))
        return buf

    def load(self, seq):
        """把一整批整数做一次 C 级批量封送，装入常驻 work，返回批长度 n。

        seq 是 array('i') 时直接 memmove 整块；list/其它可迭代时先由 array
        在 C 层批量构造再整块搬入。容量足够时不产生大块 Python 分配。
        """
        if isinstance(seq, array.array) and seq.typecode == "i":
            src = seq
            owned = False
        else:
            src = array.array("i", seq)  # 封送 1：Python 序列 -> 原生 int 块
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

    def shuffle(self, seed):
        """对常驻 work 中本批数据原地洗牌（一次 C 入口、无逐元素封送）。"""
        n = self._n
        if n >= 2:
            self._call_fast(self._ptr(self._work), n, normalize_seed(seed))
        return self

    def to_list(self):
        """封送 2：把 work 中本批结果整块转回 Python list。"""
        return list(self._work[:self._n])

    def shuffle_fast(self, seq, seed):
        """list 进 list 出：load（封送 1）-> shuffle -> to_list（封送 2）。"""
        self.load(seq)
        self.shuffle(seed)
        return self.to_list()


def shuffle(seq, seed):
    """模块级便捷函数：整批两次批量封送，返回同种子可复现的洗牌结果。

    服务端反复处理多批时，请复用同一个 ``BatchShuffler`` 实例以复用缓冲。
    """
    return BatchShuffler().shuffle_fast(seq, seed)


def shuffle_u64(seq, seed):
    """64 位 ID 批的确定性洗牌（array('Q') 原生缓冲，整批两次批量封送）。"""
    buf = array.array("Q", seq)
    n = len(buf)
    if n >= 2:
        ptr = (ctypes.c_uint64 * n).from_buffer(buf)
        _LIB.p1_shuffle_fast_u64(ptr, n, normalize_seed(seed))
    return list(buf)
