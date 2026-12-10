# -*- coding: utf-8 -*-
"""fsort —— 服务端批处理高速排序的 ctypes 批量绑定（perf lab 2）。

对应任务书的封送口径：
  * :meth:`BatchSorter.sort_buffer` 是服务端主路径：数据已经在
    ``array('i')`` 原生缓冲里，直接把地址交给 C，``from_buffer`` 式
    零拷贝，整批只有 **1 次 C 入口调用、0 次逐元素数据封送**。
  * :meth:`BatchSorter.sort_list` 是 list 进 / list 出的便捷批路径：
    ``array('i', seq)`` 批量进（封送 1）→ 一次 C 排序 →
    ``buf.tolist()`` 批量出（封送 2）。整批**恰好两次批量封送、
    一次 C 入口**，次数与 n 无关（2k 到 1M 都恒定）。

内核见 ``src/fsort.c``：有序探测 + 小数据插入 + 大批原地 MSD 基数，
排序例程自身零堆分配；所有值比较经过 C 侧计数入口，
``comparisons`` 即 ``fs_cmp_count()`` 的读数。
"""
import array
import ctypes
import os
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)

_INT_TYPECODE = "i"
_INT_ITEMSIZE = array.array(_INT_TYPECODE).itemsize

_LIB = None
for _cand in (
    os.path.join(_ROOT, "build", "plain", "libfsort.so"),
    os.path.join(_ROOT, "build", "asan", "libfsort.so"),
    os.path.join(_ROOT, "libfsort.so"),
):
    if os.path.exists(_cand):
        _LIB = ctypes.CDLL(_cand)
        break
if _LIB is None:
    raise RuntimeError("找不到 libfsort.so，先跑 make（或 make accept）")

# 用 c_void_p 直接传 array 缓冲地址：参数封送只有一个机器字，
# 避免每次构造 c_int 数组类型；缓冲在调用期间由调用方持有。
_LIB.fs_sort_i32.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
_LIB.fs_sort_i32.restype = None
_LIB.fs_introsort_i32.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
_LIB.fs_introsort_i32.restype = None
_LIB.fs_cmp_reset.argtypes = []
_LIB.fs_cmp_reset.restype = None
_LIB.fs_cmp_count.argtypes = []
_LIB.fs_cmp_count.restype = ctypes.c_uint64
_LIB.fs_kernel_name.argtypes = []
_LIB.fs_kernel_name.restype = ctypes.c_char_p
_LIB.fs_selfcheck.argtypes = []
_LIB.fs_selfcheck.restype = ctypes.c_int

KERNEL = _LIB.fs_kernel_name().decode("utf-8")
LIBRARY_PATH = _LIB._name if hasattr(_LIB, "_name") else ""


def library_path():
    """返回实际加载的 .so 路径（供报告/接口展示）。"""
    for cand in (
        os.path.join(_ROOT, "build", "plain", "libfsort.so"),
        os.path.join(_ROOT, "build", "asan", "libfsort.so"),
        os.path.join(_ROOT, "libfsort.so"),
    ):
        if os.path.exists(cand):
            return cand
    return getattr(_LIB, "_name", "libfsort.so")


def selfcheck():
    """C 层内置自检：多形态/边界与 qsort 对照，返回失败用例数（0 全过）。"""
    return int(_LIB.fs_selfcheck())


def cmp_reset():
    _LIB.fs_cmp_reset()


def cmp_count():
    return int(_LIB.fs_cmp_count())


def _sort_addr(addr, n, kernel="hybrid"):
    """一次 C 排序入口。kernel='hybrid' 为生产主路径，'intro' 为对照内核。"""
    if kernel == "intro":
        _LIB.fs_introsort_i32(addr, n)
    else:
        _LIB.fs_sort_i32(addr, n)


class BatchSorter(object):
    """服务端批处理排序器（无状态工作缓冲——内核全程原地、零堆分配）。

    保留对象是为了在服务进程里复用绑定与计数口径；每批调用彼此独立，
    同一份数据排两次结果完全相同。
    """

    def __init__(self, kernel="hybrid"):
        if kernel not in ("hybrid", "intro"):
            raise ValueError("kernel 必须是 'hybrid' 或 'intro'")
        self.kernel = kernel
        if _INT_ITEMSIZE != 4:
            raise RuntimeError("本绑定要求 array('i') 为 4 字节 C int，实际 %d"
                               % _INT_ITEMSIZE)

    def sort_buffer(self, buf, count=True):
        """对 typecode='i' 的 array.array 原地升序排序并返回统计 dict。

        数据留在原生缓冲内：1 次 C 入口，0 次数据封送、0 次堆分配。
        计时只覆盖 C 调用（含 ctypes 参数封送），即服务端“排一次”。
        """
        if not isinstance(buf, array.array) or buf.typecode != _INT_TYPECODE:
            raise TypeError("sort_buffer 需要 typecode='i' 的 array.array")
        n = len(buf)
        stats = {
            "n": n, "kernel": self.kernel, "comparisons": 0, "cmp_per_n": 0.0,
            "sort_us": 0.0, "ffi_calls": 1, "marshal_crossings": 0,
            "marshal_in_us": 0.0, "marshal_out_us": 0.0,
            "heap_extra_bytes": 0,
        }
        if n < 2:
            return stats
        if count:
            _LIB.fs_cmp_reset()
        addr = buf.buffer_info()[0]
        t0 = time.perf_counter_ns()
        _sort_addr(addr, n, self.kernel)
        t1 = time.perf_counter_ns()
        stats["sort_us"] = (t1 - t0) / 1000.0
        if count:
            c = cmp_count()
            stats["comparisons"] = c
            stats["cmp_per_n"] = c / float(n)
        return stats

    def sort_list(self, seq, count=True):
        """list/tuple -> 原生 array（封送 1）-> C 原地排序 -> list（封送 2）。

        返回 (result_list, stats)。输入序列本身不被修改。
        """
        n = len(seq)
        stats = {
            "n": n, "kernel": self.kernel, "comparisons": 0, "cmp_per_n": 0.0,
            "sort_us": 0.0, "total_us": 0.0, "ffi_calls": 1,
            "marshal_crossings": 2,
            "marshal_in_us": 0.0, "marshal_out_us": 0.0,
            "heap_extra_bytes": 0,
        }
        if n < 2:
            return list(seq), stats

        t_all0 = time.perf_counter_ns()
        t0 = time.perf_counter_ns()
        buf = array.array(_INT_TYPECODE, seq)   # 封送 1：批量 Python -> 原生 int32
        t1 = time.perf_counter_ns()
        if count:
            _LIB.fs_cmp_reset()
        addr = buf.buffer_info()[0]
        t2 = time.perf_counter_ns()
        _sort_addr(addr, n, self.kernel)       # 唯一一次 C 排序入口
        t3 = time.perf_counter_ns()
        result = buf.tolist()                   # 封送 2：批量原生 -> Python list
        t4 = time.perf_counter_ns()

        stats["marshal_in_us"] = (t1 - t0) / 1000.0
        stats["sort_us"] = (t3 - t2) / 1000.0
        stats["marshal_out_us"] = (t4 - t3) / 1000.0
        stats["total_us"] = (t4 - t_all0) / 1000.0
        if count:
            c = cmp_count()
            stats["comparisons"] = c
            stats["cmp_per_n"] = c / float(n)
        return result, stats

    # 语义化别名：服务端批处理入口（接受 list 或 array）。
    def sort_batch(self, data, count=True):
        if isinstance(data, array.array) and data.typecode == _INT_TYPECODE:
            return data, self.sort_buffer(data, count=count)
        return self.sort_list(data, count=count)


# 模块级默认排序器，供测试与小脚本直接使用。
_default = BatchSorter()


def sort_i32(seq):
    """便捷函数：返回与 sorted(seq) 一致的升序 list（整批两次封送）。"""
    out, _stats = _default.sort_list(seq)
    return out
