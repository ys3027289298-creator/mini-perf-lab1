# -*- coding: utf-8 -*-
"""区间和前缀引擎的 ctypes 绑定（perf lab · range-sum 专题）。

封送模型（题面“一万次求整批只过两次封送”）：

    data (list/array)
        └─ RangeSumTable(data)  -> p1_rs_build   第 1 次 FFI：输入整块进 C，
        │                          建好的 int64 前缀表常驻原生堆
        └─ table.batch(pairs)    -> p1_rs_batch   第 2 次 FFI：一万个区间端点
                                   数组进 C、一万个和在同一次调用里写出

表已常驻服务端时，每来一批区间只发 1 次 p1_rs_batch（入参/出参两个方向的
批量封送都在这一次调用内完成）。FFI_CALLS 是绑定层的真实进入计数，
tests/test_rs.py 与 acceptance 用它动态核对次数不随区间数增长。

仅依赖标准库 ctypes / array，不依赖 numpy。
"""
import array
import ctypes
import os
import sys

# 复用 perf1 的库搜索与加载结果：Makefile 把 src/p1_rs.c 链进同一个
# libperf1.so，因此基线 p1_range_sum 与新引擎在同一个原生库里。
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import perf1  # noqa: E402

_LIB = perf1._LIB

_I = ctypes.POINTER(ctypes.c_int)
_SZ = ctypes.c_size_t
_I64 = ctypes.c_int64
_VOIDP = ctypes.c_void_p

_LIB.p1_rs_build.argtypes = [_I, _SZ]
_LIB.p1_rs_build.restype = _VOIDP

_LIB.p1_rs_free.argtypes = [_VOIDP]
_LIB.p1_rs_free.restype = None

_LIB.p1_rs_n.argtypes = [_VOIDP]
_LIB.p1_rs_n.restype = _SZ

_LIB.p1_rs_bytes.argtypes = [_VOIDP]
_LIB.p1_rs_bytes.restype = _SZ

_LIB.p1_rs_query.argtypes = [_VOIDP, _SZ, _SZ]
_LIB.p1_rs_query.restype = _I64

_LIB.p1_rs_batch.argtypes = [_VOIDP,
                             ctypes.POINTER(_SZ),
                             ctypes.POINTER(_SZ),
                             _SZ,
                             ctypes.POINTER(_I64)]
_LIB.p1_rs_batch.restype = _SZ

# ---- 绑定层 FFI 进入计数（只统计本模块封装的四个入口）----
FFI_CALLS = {"p1_rs_build": 0, "p1_rs_query": 0,
             "p1_rs_batch": 0, "p1_rs_free": 0}


def reset_call_counter():
    for k in FFI_CALLS:
        FFI_CALLS[k] = 0


def _ffi_build(ptr, n):
    FFI_CALLS["p1_rs_build"] += 1
    return _LIB.p1_rs_build(ptr, n)


def _ffi_free(handle):
    FFI_CALLS["p1_rs_free"] += 1
    _LIB.p1_rs_free(handle)


def _ffi_query(handle, lo, hi):
    FFI_CALLS["p1_rs_query"] += 1
    return _LIB.p1_rs_query(handle, lo, hi)


def _ffi_batch(handle, lo_arr, hi_arr, k, out_arr):
    FFI_CALLS["p1_rs_batch"] += 1
    return _LIB.p1_rs_batch(handle, lo_arr, hi_arr, k, out_arr)


def _as_i32_buffer(data):
    """把输入整块拷进 typecode='i' 的原生 array（一次 C 级批量构造）。

    接受 list/tuple（逐元素转 C int，与旧 _arr 同口径）、array('i')
    （直接复用）、以及已经是 c_int 数组/带 buffer 协议的对象。
    """
    if isinstance(data, array.array):
        if data.typecode != "i":
            data = array.array("i", data)
        return data
    if isinstance(data, ctypes.Array):
        # ctypes 数组：按其长度新建 array 并批量取出；调用方也可直接走
        # RangeSumTable(buf=...) 的零拷贝 from_buffer 路径。
        return array.array("i", list(data))
    return array.array("i", data)


class RangeSumTable:
    """常驻原生侧的前缀和表。

    典型用法::

        t = RangeSumTable(values)          # 第 1 次 FFI：建表
        sums = t.batch([(0, 2000), (10, 90)])  # 第 2 次 FFI：整批查询
        t.close()

    也可用上下文管理器 ``with RangeSumTable(data) as t: ...``。
    """

    def __init__(self, data=None, *, buf=None, n=None):
        if buf is not None:
            if not isinstance(buf, array.array) or buf.typecode != "i":
                raise TypeError("buf 必须是 typecode='i' 的 array.array")
            self._buf = buf
            self._n = len(buf) if n is None else n
        else:
            if data is None:
                raise ValueError("需要提供 data 或 buf")
            self._buf = _as_i32_buffer(data)
            self._n = len(self._buf)

        if self._n != len(self._buf):
            raise ValueError("n 与缓冲长度不一致")

        # 零拷贝把 array 的原生内存交给 C；n==0 时传 NULL（C 端允许）。
        if self._n:
            self._arr = (ctypes.c_int * self._n).from_buffer(self._buf)
            ptr = ctypes.cast(self._arr, _I)
        else:
            self._arr = None
            ptr = None

        self._handle = _ffi_build(ptr, self._n)
        if not self._handle:
            raise MemoryError("p1_rs_build 返回 NULL（堆分配失败）")

    # -- 基础属性 -------------------------------------------------------
    @property
    def n(self):
        return self._n

    @property
    def handle(self):
        return self._handle

    def heap_bytes(self):
        """引擎在 C 堆上的逻辑占用字节（句柄 + n+1 个 int64 前缀）。"""
        return _LIB.p1_rs_bytes(self._handle)

    # -- 查询 -----------------------------------------------------------
    def query(self, lo, hi):
        """单次区间和（一次 FFI；热路径性能口径见 C 基准的原生直调）。"""
        return int(_ffi_query(self._handle, lo, hi))

    def batch_pairs(self, pairs):
        """整批查询：pairs 为 (lo, hi) 序列，返回 Python int 列表。

        一万个区间只触发一次 p1_rs_batch FFI。端点先用列表推导 +
        array('Q') 做 C 级整块构造，再 from_buffer 零拷贝交给 C；
        结果写进 array('q') 输出缓冲后一次性 list() 装箱——
        热路径没有逐元素 ctypes 赋值/取指。
        """
        k = len(pairs)
        if k == 0:
            return []
        los = array.array("Q", (p[0] for p in pairs))
        his = array.array("Q", (p[1] for p in pairs))
        lo_arr = (ctypes.c_size_t * k).from_buffer(los)
        hi_arr = (ctypes.c_size_t * k).from_buffer(his)
        out_buf = array.array("q", [0]) * k
        out_arr = (ctypes.c_int64 * k).from_buffer(out_buf)
        _ffi_batch(self._handle, lo_arr, hi_arr, k, out_arr)
        return list(out_buf)

    def batch_xy(self, los, his):
        """整批查询的双序列版本：los/his 为等长整数序列。

        若传入的已经是 array('Q') 或 c_size_t 数组则尽量零拷贝复用；
        结果返回 Python int 列表。
        """
        k = len(los)
        if len(his) != k:
            raise ValueError("los 与 his 长度不一致")
        if k == 0:
            return []
        if isinstance(los, ctypes.Array) and los._type_ is ctypes.c_size_t:
            lo_arr = los
        else:
            los = array.array("Q", los)
            lo_arr = (ctypes.c_size_t * k).from_buffer(los)
        if isinstance(his, ctypes.Array) and his._type_ is ctypes.c_size_t:
            hi_arr = his
        else:
            his = array.array("Q", his)
            hi_arr = (ctypes.c_size_t * k).from_buffer(his)
        out_buf = array.array("q", [0]) * k
        out_arr = (ctypes.c_int64 * k).from_buffer(out_buf)
        _ffi_batch(self._handle, lo_arr, hi_arr, k, out_arr)
        return list(out_buf)

    # -- 生命周期 -------------------------------------------------------
    def close(self):
        h = self._handle
        if h:
            _ffi_free(h)
            self._handle = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


def range_sums(data, pairs):
    """一次性便捷入口：建表 + 整批查询，返回和列表（整流程恰好 2 次 FFI）。"""
    with RangeSumTable(data) as t:
        return t.batch_pairs(pairs)
