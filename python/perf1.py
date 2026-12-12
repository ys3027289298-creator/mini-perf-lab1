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

# 按键排记录：keys/vals 等长配对，C 快内核（打包两级稳定基数 + 并行）。
_LIB.p1_sort_by_key.argtypes = [_I, _I, _SZ]
_LIB.p1_sort_by_key.restype = None
try:
    _LIB.ks_set_threads.argtypes = [ctypes.c_int]
    _LIB.ks_set_threads.restype = ctypes.c_int
    _LIB.ks_threads.restype = ctypes.c_int
    _LIB.ks_kernel_name.restype = ctypes.c_char_p
    _LIB.ks_sort_records_int_field.argtypes = [
        ctypes.c_void_p, _SZ, _SZ, _SZ]
    _LIB.ks_sort_records_int_field.restype = ctypes.c_int
except AttributeError:
    pass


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


def sort_by_key(keys, vals):
    """按 keys 升序就地排序配对记录，返回 (排序后的 keys, 排序后的 vals)。

    vals[i] 是与 keys[i] 同一条记录的载荷（如原始下标 / 记录 id）；
    相等键保持原有相对顺序（稳定）。2100 万条走 C 快内核，约几十毫秒。
    """
    k = _arr(keys)
    v = _arr(vals)
    _LIB.p1_sort_by_key(k, v, len(keys))
    return list(k), list(v)


def sort_keys(keys):
    """只有一个字段（纯键数组）时的稳定升序排序，返回新 list。"""
    n = len(keys)
    k = _arr(keys)
    # 以原下标为载荷：既驱动配对内核，又保证全等键的稳定顺序。
    v = (ctypes.c_int * n)(*range(n))
    _LIB.p1_sort_by_key(k, v, n)
    return list(k)


def sort_records(records, key=0):
    """按记录的第 key 个字段稳定排序一组定长序列（list/tuple 等）。

    记录可以有任意多个字段，也可以只有一个字段（key=0）。排序由 C
    快内核完成键的重排，再按返回的原下标置换整条记录，内容不会串位。
    返回新的 list（元素仍是原来的序列对象）。
    """
    records = list(records)
    n = len(records)
    if n < 2:
        return records
    keys = [int(r[key]) for r in records]
    _, order = sort_by_key(keys, list(range(n)))
    return [records[i] for i in order]


def set_sort_threads(threads):
    """覆盖快内核线程数（0 = 自动），返回实际生效值。"""
    return _LIB.ks_set_threads(int(threads))


def sort_threads():
    return _LIB.ks_threads()


def sort_kernel_name():
    return _LIB.ks_kernel_name().decode("utf-8", "replace")
