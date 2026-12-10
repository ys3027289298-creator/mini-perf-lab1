# -*- coding: utf-8 -*-
"""快排批处理的 Python 侧：C 快速内核的 ctypes 绑定与三种数据路径。

任务验收里的“两千条整批只过两次封送”按以下口径实现与计数：

  1. ``QuickEngine.sort_buffer(buf)`` —— 服务端批处理主路径：
     数据常驻 ``array('i')`` 原生缓冲，把缓冲地址直接传给 C 内核
     ``qf_quick_sort``，整批只有 1 次 C 入口、0 次逐元素封送，
     C 内核函数体内 0 次堆分配。

  2. ``QuickEngine.sort_list(seq)`` —— list 便捷路径：
     list -> array('i') 是第 1 次批量封送（C 级整块转换），
     1 次 C 快排调用，array -> list 是第 2 次批量封送。
     无论 n 是 2,000 还是 1,000,000，跨边界的批量搬运恒为两次。

  3. ``perf1.sort("quick", seq)`` —— lab1 既有入口（python/perf1.py），
     底层符号 ``p1_quick_sort`` 已转调同一个快速内核；它走
     ``(c_int*n)`` 入站 + ``list`` 出站的两次整块转换，行为不变。

旧事故内核 ``p1_quick_sort_naive``（每层两块 n 等大 malloc）仍绑定为
``naive_quick_sort_list``，只用于前后对比与加速比证据，服务路径不使用。
"""
import array
import ctypes
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)

_LIB = None
for _cand in (
    os.path.join(_ROOT, "build", "plain", "libperf1.so"),
    os.path.join(_ROOT, "build", "asan", "libperf1.so"),
    os.path.join(_ROOT, "libperf1.so"),
):
    if os.path.exists(_cand):
        _LIB = ctypes.CDLL(_cand)
        break
if _LIB is None:
    raise RuntimeError("找不到 libperf1.so，先跑 make")

_I = ctypes.POINTER(ctypes.c_int)
_SZ = ctypes.c_size_t

_LIB.qf_quick_sort.argtypes = [_I, _SZ]
_LIB.qf_quick_sort.restype = None
_LIB.qf_engine_name.argtypes = []
_LIB.qf_engine_name.restype = ctypes.c_char_p

_LIB.p1_quick_sort.argtypes = [_I, _SZ]
_LIB.p1_quick_sort.restype = None
_LIB.p1_quick_sort_naive.argtypes = [_I, _SZ]
_LIB.p1_quick_sort_naive.restype = None

ENGINE_ID = _LIB.qf_engine_name().decode("utf-8")

# 任务书与 bench 一直使用的窄域周期数据：(i*37) % 1000，
# n>1000 后值域固定 0..999，是重复值很多的压力分布。
CANONICAL_MOD = 1000


def canonical_data(n):
    """lab1 bench / C 自检同源的 canonical 数据。"""
    return [(i * 37) % CANONICAL_MOD for i in range(n)]


def sorted_data(n):
    return list(range(n))


def reversed_data(n):
    return list(range(n - 1, -1, -1))


def random_data(n, seed=20261211):
    """确定性 xorshift 宽域整数，便于验收复现。"""
    out = [0] * n
    s = seed & 0xFFFFFFFF
    for i in range(n):
        x = s
        x ^= (x << 13) & 0xFFFFFFFF
        x ^= x >> 17
        x ^= (x << 5) & 0xFFFFFFFF
        s = x & 0xFFFFFFFF
        out[i] = (s % 200000) - 100000
    return out


def duplicate_data(n, mod=100, seed=777):
    out = [0] * n
    s = seed & 0xFFFFFFFF
    for i in range(n):
        x = s
        x ^= (x << 13) & 0xFFFFFFFF
        x ^= x >> 17
        x ^= (x << 5) & 0xFFFFFFFF
        s = x & 0xFFFFFFFF
        out[i] = s % mod
    return out


PATTERNS = {
    "canonical": canonical_data,
    "sorted": sorted_data,
    "reverse": reversed_data,
    "rand32": random_data,
    "same": lambda n: [42] * n,
    "dup100": duplicate_data,
}


def native_pointer(buf):
    """array('i') 原生缓冲地址的 ctypes 指针（零拷贝，不复制数据）。"""
    return ctypes.cast(buf.buffer_info()[0], _I)


def expected_sorted(seq):
    """系统自带排序作为正确性 oracle（任务要求“与升序完全一致”）。"""
    return sorted(seq)


class QuickEngine(object):
    """常驻快排引擎：绑定一次 C 函数，缓冲可跨批复用。

    ``c_calls`` 是探针计数：每进入一次 C 内核 +1，供封送检查断言
    “每批恰好一次 C 入口”。
    """

    def __init__(self, kernel="fast"):
        if kernel == "fast":
            self._fn = _LIB.qf_quick_sort
            self.kernel_id = ENGINE_ID
        elif kernel == "abi":
            # lab1 既有 ABI 符号 p1_quick_sort（内部转调同一内核）
            self._fn = _LIB.p1_quick_sort
            self.kernel_id = "p1_quick_sort->" + ENGINE_ID
        elif kernel == "naive":
            self._fn = _LIB.p1_quick_sort_naive
            self.kernel_id = "p1_quick_sort_naive(legacy)"
        else:
            raise ValueError("未知 kernel=%r" % (kernel,))
        self.c_calls = 0

    def sort_buffer(self, buf):
        """零拷贝原地排序 array('i')；计时主口径只含这一次 C 调用。"""
        if not isinstance(buf, array.array) or buf.typecode != "i":
            raise TypeError("sort_buffer 需要 typecode='i' 的 array.array")
        self.c_calls += 1
        self._fn(native_pointer(buf), len(buf))

    def sort_list(self, seq):
        """list -> list 整批路径：两次批量封送 + 一次 C 调用，返回新 list。"""
        buf = array.array("i", seq)   # 封送 1：list 整块 -> 原生缓冲
        self.c_calls += 1
        self._fn(native_pointer(buf), len(buf))  # 唯一 C 内核入口
        return buf.tolist()          # 封送 2：原生缓冲整块 -> list

    def sort_list_naive(self, seq):
        """旧事故内核的 list 路径（对照用，慢且有大块堆分配）。"""
        buf = (ctypes.c_int * len(seq))(*seq)
        self.c_calls += 1
        _LIB.p1_quick_sort_naive(buf, len(seq))
        return list(buf)


def quick_sort(seq):
    """模块级便捷函数：list 进 list 出（两次批量封送）。"""
    return QuickEngine("fast").sort_list(seq)


if __name__ == "__main__":
    # 简单冒烟：python3 -I python/quick_lab.py
    data = canonical_data(20)
    print("engine:", ENGINE_ID)
    print("input   :", data)
    print("sorted  :", quick_sort(data))
    buf = array.array("i", reversed_data(10))
    QuickEngine().sort_buffer(buf)
    print("reverse buffer:", list(buf))
    assert quick_sort(data) == sorted(data)
    assert list(buf) == sorted(reversed_data(10))
    print("quick_lab smoke OK")
