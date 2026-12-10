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


class SampleSpec(ctypes.Structure):
    """对应 C 端 struct p1_sample_spec：一个批次一条（seed, k）。"""
    _fields_ = [("seed", ctypes.c_uint), ("k", ctypes.c_uint)]


_LIB.p1_sample_batches.argtypes = [
    _I, _SZ, ctypes.POINTER(SampleSpec), _SZ, _I,
]
_LIB.p1_sample_batches.restype = ctypes.c_long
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


# ---- 采样：缓冲驻留 + 整批两次封送 ----

def as_int_buffer(seq):
    """把数据一次性拷进原生内存；返回的缓冲跨调用复用，避免逐条重封送。"""
    return _arr(seq)


def sample_k(buf, n, k, seed):
    """单批采样。buf 是 as_int_buffer 建好的驻留缓冲（零入参封送）。"""
    out = (ctypes.c_int * k)()
    m = _LIB.p1_sample_k(buf, n, out, k, ctypes.c_uint(seed))
    return list(out)[:m]


def sample_batches(buf, n, batches):
    """整批采样：batches 为 (seed, k) 序列。

    整批只过两次封送：spec 数组进 C 一次，out 数组回 Python 一次；
    输入数据 buf 已驻留在原生侧，不重复封送。
    返回按批次切好的 list[list[int]]。
    """
    specs = (SampleSpec * len(batches))(*(
        SampleSpec(ctypes.c_uint(s), ctypes.c_uint(k)) for s, k in batches))
    total = sum(k for _, k in batches)
    out = (ctypes.c_int * total)()
    m = _LIB.p1_sample_batches(buf, n, specs, len(batches), out)
    if m < 0:
        raise ValueError("p1_sample_batches 参数非法（k 超过 n 或空指针）")
    flat = list(out)[:m]
    result, pos = [], 0
    for _, k in batches:
        result.append(flat[pos:pos + k])
        pos += k
    return result
