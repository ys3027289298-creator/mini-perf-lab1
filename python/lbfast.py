# -*- coding: utf-8 -*-
"""Perf Lab 2 绑定：有序表 lower_bound 的快路径与旧逐条基线。

两条路径对应任务里的两种世界：

旧基线（``baseline_query_all`` / ``old_lower_bound_once``）：
  一万次查询 = 一万次 ctypes 跨边界；每次都把整张 2000 元素的 Python list
  重新转换成一个全新的 c_int 数组（封送），再调 C 里故意写成逐个比较的
  ``p1_lower_bound``（libperf1.so，线性扫描）。

新快路径（``LowerBoundIndex``）：
  基准表只在构造索引时一次性落地为原生内存并在 C 侧建两级块目录（服务端
  索引路径，常驻）；一万个 key 的整批查询走 ``load_keys``（封送①：整批
  批量入）→ ``query_batch``（恰好一次 C 批量调用，无逐元素跨边界）→
  ``results``（封送②：整批位置批量出）。无论 key 多少、表多大，
  每批的数据封送恒为两次。

另提供 ``batch_buffers`` / numpy 路径：调用方自持原生缓冲时连两次批量
搬运都省掉，只剩一次 C 调用（零拷贝）。
"""
import array
import ctypes
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)


def _find_lib(name):
    for cand in (
        os.path.join(_ROOT, "build", "plain", name),
        os.path.join(_ROOT, "build", "asan", name),
        os.path.join(_ROOT, name),
    ):
        if os.path.exists(cand):
            return ctypes.CDLL(cand)
    raise RuntimeError("找不到 %s，先在仓库根目录跑 make" % name)


_LIB = _find_lib("liblb.so")
try:
    _PERF1 = _find_lib("libperf1.so")
except RuntimeError:
    _PERF1 = None  # 基线剖析需要时由 bench 脚本先 make


_I = ctypes.POINTER(ctypes.c_int)
_U64P = ctypes.POINTER(ctypes.c_uint64)
_SZ = ctypes.c_size_t

_LIB.lb_lower_bound_i32.argtypes = [_I, _SZ, ctypes.c_int]
_LIB.lb_lower_bound_i32.restype = _SZ

_LIB.lb_lower_bound_batch_i32.argtypes = [_I, _SZ, _I, _SZ, _U64P]
_LIB.lb_lower_bound_batch_i32.restype = None

_LIB.lb_index_build_i32.argtypes = [_I, _SZ]
_LIB.lb_index_build_i32.restype = ctypes.c_void_p

_LIB.lb_index_free.argtypes = [ctypes.c_void_p]
_LIB.lb_index_free.restype = None

_LIB.lb_index_lower_bound.argtypes = [ctypes.c_void_p, ctypes.c_int]
_LIB.lb_index_lower_bound.restype = _SZ

_LIB.lb_index_batch_i32.argtypes = [ctypes.c_void_p, _I, _SZ, _U64P]
_LIB.lb_index_batch_i32.restype = None

for _name in ("lb_index_n", "lb_index_dir_bytes", "lb_index_table_bytes"):
    getattr(_LIB, _name).argtypes = [ctypes.c_void_p]
    getattr(_LIB, _name).restype = _SZ

if _PERF1 is not None:
    _PERF1.p1_lower_bound.argtypes = [_I, _SZ, ctypes.c_int]
    _PERF1.p1_lower_bound.restype = ctypes.c_long

# libc memmove：原生缓冲之间的整块 C 级搬运
_libc = ctypes.CDLL(None)
_libc.memmove.argtypes = [ctypes.c_void_p, ctypes.c_void_p, _SZ]
_libc.memmove.restype = ctypes.c_void_p

_INT_BYTES = array.array("i").itemsize
_U64_BYTES = array.array("Q").itemsize
assert _INT_BYTES == 4 and _U64_BYTES == 8, "本平台约定 int32 / uint64"

try:
    import numpy as _np
except ImportError:  # numpy 仅用于零拷贝/大表对拍，不是必需依赖
    _np = None


# --------------------------------------------------------------------------
# 旧基线：逐条查询，每条都重新封送整张表
# --------------------------------------------------------------------------

def old_marshal_table(table):
    """旧路径的进封送：Python 序列 -> 全新 c_int 数组（每次调用都分配+转换）。"""
    return (ctypes.c_int * len(table))(*table)


def old_lower_bound_once(table, key):
    """一次旧查询：一次封送 + 一次 C 线性 lower_bound。"""
    if _PERF1 is None:
        raise RuntimeError("基线需要 libperf1.so，先跑 make")
    a = old_marshal_table(table)
    return int(_PERF1.p1_lower_bound(a, len(table), key))


def baseline_query_all(table, keys):
    """一万次查询的忠实复刻：len(keys) 次跨边界、len(keys) 次整表封送。"""
    if _PERF1 is None:
        raise RuntimeError("基线需要 libperf1.so，先跑 make")
    n = len(table)
    fn = _PERF1.p1_lower_bound
    out = []
    for key in keys:
        a = (ctypes.c_int * n)(*table)   # 每次都重新封送 2000 个元素
        out.append(int(fn(a, n, key)))
    return out


def baseline_marshal_in(table):
    """单独量"封送进"这一段的耗时（不调 C 查找）。"""
    return old_marshal_table(table)


def baseline_c_scan(buf, n, key):
    """对已封送好的 ctypes 缓冲直接调 C 线性扫描（量 C 段，不含封送）。"""
    return int(_PERF1.p1_lower_bound(buf, n, key))


# --------------------------------------------------------------------------
# 新快路径：常驻索引 + 每批两次批量封送
# --------------------------------------------------------------------------

def _native_int_ptr(table):
    """把 table 变成可传给 C 的 int32 指针，同时返回需要保活的缓冲对象。"""
    if isinstance(table, array.array):
        if table.typecode != "i":
            raise TypeError("array 必须是 typecode='i'（int32）")
        addr, _ = table.buffer_info()
        return ctypes.cast(addr, _I), table
    if _np is not None and isinstance(table, _np.ndarray):
        if table.dtype != _np.int32:
            table = _np.ascontiguousarray(table, dtype=_np.int32)
        if not table.flags["C_CONTIGUOUS"]:
            table = _np.ascontiguousarray(table)
        return table.ctypes.data_as(_I), table
    # list / tuple / 其它可迭代：一次性封送成常驻 ctypes 数组（索引构建只用一次）
    buf = (ctypes.c_int * len(table))(*table)
    return ctypes.cast(buf, _I), buf


def _as_int_ptr(buf):
    if isinstance(buf, array.array):
        if buf.typecode != "i":
            raise TypeError("需要 array('i')")
        addr, _ = buf.buffer_info()
        return ctypes.cast(addr, _I)
    if _np is not None and isinstance(buf, _np.ndarray):
        return _np.ascontiguousarray(buf, dtype=_np.int32).ctypes.data_as(_I)
    raise TypeError("keys 需要 array('i') 或 numpy.int32 连续数组")


def _as_u64_ptr(buf):
    if isinstance(buf, array.array):
        if buf.typecode != "Q":
            raise TypeError("out 需要 array('Q')（uint64）")
        addr, _ = buf.buffer_info()
        return ctypes.cast(addr, _U64P)
    if _np is not None and isinstance(buf, _np.ndarray):
        if buf.dtype not in (_np.uint64, _np.int64):
            raise TypeError("out 需要 numpy uint64/int64 数组")
        b = _np.ascontiguousarray(buf)
        return b.ctypes.data_as(_U64P)
    raise TypeError("out 需要 array('Q') 或 numpy uint64/int64 数组")


class LowerBoundIndex(object):
    """服务端索引路径上的常驻下界索引。

    用法（list 进 list 出，整批恰好两次数据封送）::

        idx = LowerBoundIndex(sorted_table)   # 基准表一次性落地 + 建目录
        positions = idx.batch(keys)           # 10k key 一批

    分步等价写法（便于剖析/计数）::

        idx.load_keys(keys)   # 封送①：整批 key 批量进入常驻缓冲
        idx.query_batch()     # 一次 C 批量调用（内部走索引 + AVX2）
        pos = idx.results()   # 封送②：整批位置批量转回 list
    """

    def __init__(self, table):
        ptr, keepalive = _native_int_ptr(table)
        self._keepalive = keepalive      # 保证构造期间源缓冲存活（C 内会复制）
        self._n = len(table)
        self._h = _LIB.lb_index_build_i32(ptr, self._n)
        if not self._h:
            raise MemoryError("lb_index_build_i32 失败（OOM？）")
        self._keys = array.array("i")    # 跨批复用的 key 原生缓冲
        self._out = array.array("Q")     # 跨批复用的位置原生缓冲
        self._m = 0
        self.marshal_in_count = 0        # 已发生的批量入封送次数（每 load 一次 +1）
        self.marshal_out_count = 0       # 已发生的批量出封送次数（每 results 一次 +1）
        self._closed = False

    # -- 诊断 --
    @property
    def n(self):
        return int(_LIB.lb_index_n(self._h))

    @property
    def dir_bytes(self):
        return int(_LIB.lb_index_dir_bytes(self._h))

    @property
    def table_bytes(self):
        return int(_LIB.lb_index_table_bytes(self._h))

    # -- 单查（一次 C 调用；适合接口上的单次查询） --
    def query(self, key):
        return int(_LIB.lb_index_lower_bound(self._h, ctypes.c_int(int(key))))

    # -- 批量两段式封送路径 --
    def _reserve_keys(self, m):
        if len(self._keys) < m:
            self._keys.extend(array.array("i", [0]) * (m - len(self._keys)))

    def _reserve_out(self, m):
        if len(self._out) < m:
            self._out.extend(array.array("Q", [0]) * (m - len(self._out)))

    def load_keys(self, keys):
        """封送①：把整批 key 一次性批量装入常驻原生缓冲。返回批长度 m。"""
        if isinstance(keys, array.array) and keys.typecode == "i":
            src = keys
        else:
            src = array.array("i", keys)  # C 级批量构造：一次边界搬运整块
        m = len(src)
        self._m = m
        self._reserve_keys(m)
        if m:
            _libc.memmove(self._keys.buffer_info()[0],
                          src.buffer_info()[0], m * _INT_BYTES)
        self.marshal_in_count += 1
        return m

    def query_batch(self):
        """对已 load 的整批 key 发起恰好一次 C 批量索引查询。"""
        m = self._m
        self._reserve_out(m)
        if m:
            kp = (ctypes.c_int * len(self._keys)).from_buffer(self._keys)
            op = (ctypes.c_uint64 * len(self._out)).from_buffer(self._out)
            _LIB.lb_index_batch_i32(self._h, kp, m, op)
        return self

    def results(self):
        """封送②：把整批位置批量转回 Python list（array.tolist 为 C 级批量转换）。"""
        out = self._out[:self._m].tolist()
        self.marshal_out_count += 1
        return out

    def batch(self, keys):
        """list/序列 -> list：load_keys + query_batch + results。"""
        self.load_keys(keys)
        self.query_batch()
        return self.results()

    def batch_staged_arrays(self, keys):
        """显式走两段并返回 (positions, 分段计数)，供验收脚本核对封送次数。"""
        self.load_keys(keys)
        self.query_batch()
        return self.results(), (self.marshal_in_count, self.marshal_out_count)

    # -- 零拷贝原生缓冲路径：调用方持有 array/numpy，只剩一次 C 调用 --
    def batch_buffers(self, keys, out):
        """keys: array('i')/np.int32；out: array('Q')/np.uint64|int64。
        直接把两块原生缓冲的指针交给 C，无批量拷贝、无 Python 逐元素转换。"""
        m = len(keys)
        if len(out) < m:
            raise ValueError("out 缓冲长度不足")
        _LIB.lb_index_batch_i32(self._h, _as_int_ptr(keys), m, _as_u64_ptr(out))
        return out

    def close(self):
        if not self._closed:
            _LIB.lb_index_free(self._h)
            self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


def batch_lower_bound(table, keys):
    """模块级一次性便捷封装（每次新建索引；服务端请复用 LowerBoundIndex）。"""
    with LowerBoundIndex(table) as idx:
        return idx.batch(keys)
