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

# ---- 缺数查找快内核（perf lab 1 验收任务）----
_LIB.p1_find_missing.argtypes = [_I, _SZ, ctypes.c_int, ctypes.c_int]
_LIB.p1_find_missing.restype = _LG
_LIB.p1_find_missing_fast.argtypes = [_I, _SZ, ctypes.c_int, ctypes.c_int]
_LIB.p1_find_missing_fast.restype = ctypes.c_int
_LIB.p1_find_missing_marker.argtypes = [_I, _SZ, ctypes.c_int, ctypes.c_int,
                                       ctypes.POINTER(ctypes.c_int)]
_LIB.p1_find_missing_marker.restype = ctypes.c_int
_LIB.p1_missing_kernel_name.argtypes = []
_LIB.p1_missing_kernel_name.restype = ctypes.c_char_p
_LIB.p1_missing_force_kernel.argtypes = [ctypes.c_char_p]
_LIB.p1_missing_force_kernel.restype = ctypes.c_char_p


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


# ---- 缺数查找 ----

def find_missing(seq, lo, hi):
    """从 list/tuple 找 [lo, hi] 中唯一缺失的数（会复制成 C 数组）。

    契约：seq 含 n 个互不相同的 int，区间宽 n+1，恰缺一个。
    走 p1_find_missing：契约形状下内部转调 XOR 快内核。
    """
    a = _arr(seq)
    return int(_LIB.p1_find_missing(a, len(seq), lo, hi))


def find_missing_buffer(buf, lo, hi):
    """原生缓冲路径：buf 是 array('i')，整块零拷贝交给 C，只计一次调用。"""
    import array as _array
    if not isinstance(buf, _array.array) or buf.typecode != "i":
        raise TypeError("find_missing_buffer 需要 array('i')")
    ptr = ctypes.cast(buf.buffer_info()[0], _I)
    return int(_LIB.p1_find_missing(ptr, len(buf), lo, hi))


def find_missing_fast_buffer(buf, lo, hi):
    """直接调用 XOR 快内核符号（不经 p1_find_missing 的宽度分支）。"""
    import array as _array
    if not isinstance(buf, _array.array) or buf.typecode != "i":
        raise TypeError("find_missing_fast_buffer 需要 array('i')")
    ptr = ctypes.cast(buf.buffer_info()[0], _I)
    return int(_LIB.p1_find_missing_fast(ptr, len(buf), lo, hi))


def find_missing_marker_buffer(buf, lo, hi):
    """字节标记参考实现（两趟扫描、O(w) 字节），仅供对拍。"""
    import array as _array
    if not isinstance(buf, _array.array) or buf.typecode != "i":
        raise TypeError("find_missing_marker_buffer 需要 array('i')")
    ptr = ctypes.cast(buf.buffer_info()[0], _I)
    ok = ctypes.c_int(0)
    got = int(_LIB.p1_find_missing_marker(ptr, len(buf), lo, hi, ctypes.byref(ok)))
    return got if ok.value else None


def missing_kernel():
    """当前选中的缺数内核名：avx512 / avx2 / scalar。"""
    return _LIB.p1_missing_kernel_name().decode("ascii", "replace")


def missing_force_kernel(name):
    """强制内核（"scalar"/"avx2"/"avx512"）；传 None 恢复自动分派。
    返回实际生效的内核名。"""
    raw = None if name is None else name.encode("ascii")
    return _LIB.p1_missing_force_kernel(raw).decode("ascii", "replace")
