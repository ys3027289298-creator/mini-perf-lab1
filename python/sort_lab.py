# -*- coding: utf-8 -*-
"""排序批处理卡的 Python 侧：高速基数内核的 ctypes 整批绑定与数据生成。

封送口径（任务验收“两千条整批只过两次封送”）：

  * ``SortEngine.sort_buffer(buf)`` —— 服务端主路径：数据常驻
    ``array('i')`` 原生缓冲，把缓冲地址零拷贝交给 C 内核原地排序，
    整批只有 1 次 C 入口调用、0 次逐元素封送；C 内核自身 0 堆分配
    （工作区是 C 内静态 BSS 池或调用方缓冲）。

  * ``SortEngine.sort_list(seq)`` —— list 便捷路径：
    list -> array('i') 是第 1 次批量封送（C 级整块转换），
    一次 C 排序调用，array -> list 是第 2 次批量封送。
    无论 n 是 2,000 还是 1,000,000，跨边界的批量搬运恒为两次。

  * 旧 lab 绑定 ``perf1.sort("insertion", data)`` 走
    ``(c_int*n)(*data)``，是 n 次逐元素 Python->C 转换，作为慢基线保留。
"""
import array
import ctypes
import os
import random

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

_LIB.p1_fast_sort.argtypes = [_I, _SZ]
_LIB.p1_fast_sort.restype = None
_LIB.p1_sort_radix_buf.argtypes = [_I, _SZ, _I]
_LIB.p1_sort_radix_buf.restype = None
_LIB.p1_insertion_sort.argtypes = [_I, _SZ]
_LIB.p1_insertion_sort.restype = None
_LIB.p1_sort_engine_name.argtypes = []
_LIB.p1_sort_engine_name.restype = ctypes.c_char_p

ENGINE_ID = _LIB.p1_sort_engine_name().decode("utf-8")

# 验收四点：两千 / 两万 / 二十万 / 一百万。
POINTS = (2000, 20000, 200000, 1_000_000)

# 各点“排一次”的硬/预算门（微秒，中位数口径）。2000 与 1M 是题面硬指标，
# 中间两点按 O(n) 线性预算并留足余量，用于“四点都达标”的逐点判定。
BUDGET_US = {
    2000: 30.0,        # 题面：排一次不超过 30 us
    20000: 250.0,      # 30us 的 10 倍线性外推 = 300，取 250 更严
    200000: 2500.0,    # 同上 100 倍 = 3000，取 2500
    1_000_000: 50_000.0,  # 题面：一百万条不超过 50 ms
}

SPEEDUP_MIN = 35.0


def native_pointer(buf):
    """把 array('i') 的原生缓冲零拷贝地交给 ctypes 指针形参。"""
    return ctypes.cast(buf.buffer_info()[0], _I)


def gen_data(n, kind="canonical", seed=20261211):
    """生成验收用分布。

    canonical 与 lab 基线 bench/bench.py 同构 ``(i*37) % 1000``（2000 条
    恰为两个 0..999 排列周期，含重复值、顺序结构化）；其余分布覆盖随机
    int32（含负数/边界附近）、窄基数、全相同、已升序、完全逆序与 lab±50。
    """
    n = int(n)
    if kind == "canonical":
        return [(i * 37) % 1000 for i in range(n)]
    if kind == "rand32":
        rng = random.Random(seed)
        return [rng.getrandbits(32) - (1 << 31) for _ in range(n)]
    if kind == "rand_pm500k":
        rng = random.Random(seed + 1)
        return [rng.randrange(-500_000, 500_000) for _ in range(n)]
    if kind == "narrow":
        rng = random.Random(seed + 2)
        return [rng.randrange(4) for _ in range(n)]
    if kind == "same":
        return [20261211] * n
    if kind == "sorted":
        return list(range(n))
    if kind == "reverse":
        return list(range(n, 0, -1))
    if kind == "lab_pm50":
        return [((i * 37) % 100) - 50 for i in range(n)]
    if kind == "rand100k":
        rng = random.Random(seed + 3)
        return [rng.randrange(100_000) for _ in range(n)]
    raise ValueError("未知数据分布 %r" % kind)


KINDS = ("canonical", "rand32", "rand_pm500k", "narrow", "same",
         "sorted", "reverse", "lab_pm50", "rand100k")


def is_ascending(seq):
    return all(seq[i - 1] <= seq[i] for i in range(1, len(seq)))


class SortEngine(object):
    """常驻排序引擎：绑定一次 C 函数；一把锁由服务层保证串行使用。

    c_calls 是探针计数：每进入一次 C 排序内核 +1，供封送检查断言
    “每批恰好一次 C 入口”。
    """

    def __init__(self):
        self._fn = _LIB.p1_fast_sort
        self._insertion = _LIB.p1_insertion_sort
        self.c_calls = 0
        self.insertion_calls = 0

    def sort_buffer(self, buf):
        """零拷贝原地排序 array('i')；计时主口径，只含一次 ctypes C 调用。"""
        if not isinstance(buf, array.array) or buf.typecode != "i":
            raise TypeError("sort_buffer 需要 typecode='i' 的 array.array")
        n = len(buf)
        self.c_calls += 1
        if n >= 2:
            self._fn(native_pointer(buf), n)
        return buf

    def sort_list(self, seq):
        """list -> list：两次整块批量封送 + 一次 C 调用，返回升序新 list。"""
        buf = array.array("i", seq)          # 封送 1：list -> 原生 array
        self.c_calls += 1
        if len(buf) >= 2:
            self._fn(native_pointer(buf), len(buf))  # 唯一 C 内核入口
        return buf.tolist()                  # 封送 2：原生 array -> list

    def insertion_buffer(self, buf):
        """旧 O(n^2) 插入基线的同口径零拷贝调用（加速比对照用）。"""
        if not isinstance(buf, array.array) or buf.typecode != "i":
            raise TypeError("insertion_buffer 需要 typecode='i' 的 array.array")
        n = len(buf)
        self.insertion_calls += 1
        if n >= 2:
            self._insertion(native_pointer(buf), n)
        return buf


def fast_sort(seq):
    """模块级便捷函数：list 进 list 出（两次批量封送）。"""
    return SortEngine().sort_list(seq)


if __name__ == "__main__":
    # 冒烟：python3 -I python/sort_lab.py
    for data in ([3, 1, 2, 2, 0, -5, 7], [2000, 1, -1, 0x7FFFFFFF, -0x80000000]):
        eng = SortEngine()
        out = eng.sort_list(data)
        print(ENGINE_ID, data, "->", out, "ok=", out == sorted(data),
              "c_calls=", eng.c_calls)
    n = 2000
    d = gen_data(n, "canonical")
    eng = SortEngine()
    b = array.array("i", d)
    eng.sort_buffer(b)
    print("canonical n=%d sorted=%s first=%d" % (n, is_ascending(list(b)), b[0]))
