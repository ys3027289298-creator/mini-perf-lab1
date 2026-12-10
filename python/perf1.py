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


# ==========================================================================
# perf lab 2：第 K 小高速路径 + 整批两次封送
#
# 旧 kth() 每次调用都 (c_int*n)(*seq) 逐元素建数组、进 C 后再拷贝一份
# 冒泡排序：一次调用 = 一次封送，B 批就是 B 次封送、B 次原生调用，
# 且 C 侧那份 n int 拷贝使峰值堆到输入的两倍。
#
# 新路径直接把数据打进一个 array('i') 连续块，把块首地址交给 C：
#   - 单次 kth_fast：整块进 C 一次，C 内零堆分配、就地选择；
#   - kth_batch_report：B 个批次拼成一个负载块，off/len/k 用三个 Q 数组
#     描述，C 的 p2_kth_batch 一次调用处理完全部 B 批，结果写进一个 out
#     块、每批纳秒写进 ns 块。整个批次任务只有「输入块 / 输出块」两次
#     整块封送、一次原生调用。
# ==========================================================================

import array as _array

if _array.array("i").itemsize != 4:
    raise RuntimeError("p2_kth 绑定要求 array('i') 为 4 字节 int")

_LIB.p2_kth_select.argtypes = [ctypes.c_void_p, _SZ, _SZ]
_LIB.p2_kth_select.restype = ctypes.c_int
_LIB.p2_kth_batch.argtypes = [
    ctypes.c_void_p, _SZ,          # data, total
    ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,  # off, len, k
    _SZ,                           # B
    ctypes.c_void_p, ctypes.c_void_p,  # out, ns_each (可 NULL)
]
_LIB.p2_kth_batch.restype = ctypes.c_int

# 封送审计：测试与基准据此机械核对「整批只过两次封送 / 一次原生调用」
MARSHAL_AUDIT = {
    "kth_fast_calls": 0,
    "kth_array_calls": 0,
    "batch_native_calls": 0,
    "bulk_input_blocks": 0,
    "bulk_output_blocks": 0,
    "python_fallback_jobs": 0,
}

_I32_MIN = -(1 << 31)
_I32_MAX = (1 << 31) - 1


def _fits_i32(seq):
    for v in seq:
        if not isinstance(v, int) or isinstance(v, bool):
            return False
        if v < _I32_MIN or v > _I32_MAX:
            return False
    return True


def kth_array(buf, k):
    """对已驻留原生内存的 array('i') 做一次第 k 小（0-based）。
    不做任何拷贝/封送转换，只把块首地址传给 C。"""
    MARSHAL_AUDIT["kth_array_calls"] += 1
    return _LIB.p2_kth_select(buf.buffer_info()[0], len(buf), k)


def kth_fast(seq, k):
    """单次第 k 小：seq(list/tuple/array) -> int。
    数据整块封送一次进 C（一个 array('i') 块），C 内零堆分配。"""
    MARSHAL_AUDIT["kth_fast_calls"] += 1
    if isinstance(seq, _array.array) and seq.typecode == "i":
        return kth_array(seq, k)
    buf = _array.array("i", seq)
    MARSHAL_AUDIT["bulk_input_blocks"] += 1
    return _LIB.p2_kth_select(buf.buffer_info()[0], len(buf), k)


def kth_reference(seq, k):
    """纯 Python 参考：完整排序后取第 k 个（0-based），用于对拍。"""
    return sorted(seq)[k]


def kth_batch_report(jobs, with_timing=True):
    """整批第 K 小。

    jobs：可迭代对象，每项为 (data, k)，data 为 int 序列、k 为 0-based 秩。
    返回 dict：
      results      : [{"value","n","k","ns","engine"}, ...]，与 jobs 同序
      native_calls : 走 C 的批次数组对 p2_kth_batch 的调用次数（通常 1）
      marshal_blocks: C 路径的整块封送次数（输入负载块 + 输出结果块 = 2）
      engine       : "c-int32"（全部）或 "mixed"（含 int32 域外整数，
                     域外批次走等价的 sorted 参考路径，结果同样正确）
    每个请求里所有 int32 批次仍拼成一个负载、只做一次原生批量调用。
    """
    jobs = list(jobs)
    B = len(jobs)
    if B == 0:
        return {"results": [], "native_calls": 0, "marshal_blocks": 0,
                "engine": "c-int32"}

    results = [None] * B
    c_idx = [i for i, (data, _k) in enumerate(jobs) if _fits_i32(data)]
    c_set = set(c_idx)
    py_idx = [i for i in range(B) if i not in c_set]

    # ---- int32 批次：拼一个负载块，一次 C 批量调用 ----
    if c_idx:
        payload = _array.array("i")
        off = _array.array("Q")
        lens = _array.array("Q")
        ks = _array.array("Q")
        for i in c_idx:
            data, k = jobs[i]
            off.append(len(payload))
            lens.append(len(data))
            ks.append(k)
            payload.extend(data)

        C = len(c_idx)
        out = _array.array("i", [0]) * C
        ns = _array.array("Q", [0]) * C if with_timing else None

        MARSHAL_AUDIT["batch_native_calls"] += 1
        MARSHAL_AUDIT["bulk_input_blocks"] += 1
        MARSHAL_AUDIT["bulk_output_blocks"] += 1

        rc = _LIB.p2_kth_batch(
            payload.buffer_info()[0], len(payload),
            off.buffer_info()[0], lens.buffer_info()[0], ks.buffer_info()[0],
            C, out.buffer_info()[0],
            ns.buffer_info()[0] if ns is not None else None,
        )
        if rc != 0:
            raise RuntimeError("p2_kth_batch 失败，rc=%d（参数非法）" % rc)

        for slot, i in enumerate(c_idx):
            results[i] = {
                "value": out[slot], "n": lens[slot], "k": ks[slot],
                "ns": ns[slot] if ns is not None else 0,
                "engine": "c-int32",
            }

    # ---- int32 域外批次：纯 Python 完整排序参考（正确性兜底） ----
    for i in py_idx:
        data, k = jobs[i]
        MARSHAL_AUDIT["python_fallback_jobs"] += 1
        results[i] = {"value": sorted(data)[k], "n": len(data), "k": k,
                      "ns": 0, "engine": "python-sorted"}

    engine = "c-int32" if not py_idx else "mixed"
    return {"results": results,
            "native_calls": 1 if c_idx else 0,
            "marshal_blocks": 2 if c_idx else 0,
            "engine": engine}


def kth_batch(jobs):
    """kth_batch_report 的精简版：只返回每批的值 list。"""
    return [r["value"] for r in kth_batch_report(jobs)["results"]]


def reset_marshal_audit():
    for k in MARSHAL_AUDIT:
        MARSHAL_AUDIT[k] = 0
