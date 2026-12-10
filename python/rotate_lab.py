# -*- coding: utf-8 -*-
"""旋转实验的 Python 侧：慢基线（逐位搬移）+ C 快速内核的 ctypes 绑定。

三条路径，封送次数口径不同，验收脚本分别计时：

  1. ``naive_rotate_left`` —— 纯 Python 逐位搬移基线：把“首元素搬末尾”
     这一单步重复 k 遍，O(n*k)，每个元素的移动都在 Python 层逐次发生，
     也就是任务书里 2000 条左转 5 位约 2.6 ms 的那条慢路径。

  2. ``RotateEngine.rotate_buffer(buf, k)`` —— 服务端批处理主路径：
     数据常驻 ``array('i')`` 原生缓冲，直接把缓冲指针交给 C 内核原地旋转，
     整批只有一次 C 入口调用、零逐元素封送、函数内零堆分配。

  3. ``RotateEngine.rotate_list(seq, k)`` —— list 便捷路径：
     list -> array 是第 1 次批量封送（C 级整块转换），
     一次 C 旋转调用，array -> list 是第 2 次批量封送。
     无论 n 多大，跨边界的批量搬运恒为两次，与条数无关。
"""
import array
import ctypes
import os
import sys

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

for _name in ("rot_left_reverse", "rot_left_cycle", "rot_left_fast",
              "rot_right_reverse", "rot_right_cycle", "rot_right_fast"):
    _fn = getattr(_LIB, _name)
    _fn.argtypes = [_I, _SZ, _SZ]
    _fn.restype = _SZ

_LIB.rot_left_copy.argtypes = [_I, _I, _SZ, _SZ]
_LIB.rot_left_copy.restype = _SZ
_LIB.rot_engine_name.argtypes = []
_LIB.rot_engine_name.restype = ctypes.c_char_p

# 与 C 侧算法标识一致，落库时用它标明每批走的内核。
ENGINE_ID = _LIB.rot_engine_name().decode("utf-8")

ALGOS = ("fast", "cycle", "reverse")
_C_FN = {
    "fast": _LIB.rot_left_fast,
    "cycle": _LIB.rot_left_cycle,
    "reverse": _LIB.rot_left_reverse,
}


def native_pointer(buf):
    """把 array('i') 的原生缓冲零拷贝地交给 ctypes 指针形参。

    优先直接传 array（现代 ctypes 接受缓冲协议对象）；失败时用
    buffer_info 的地址 cast，两种方式都不复制数据。
    """
    return ctypes.cast(buf.buffer_info()[0], _I)


def naive_rotate_left(seq, k):
    """逐位搬移基线（原地修改 list 并返回它）。

    与 C 版 p1_left_rotate / rot_left_* 的语义完全一致：
    重复 k 次“首元素移到末尾”。k 先按 n 取模；k==0 时循环体不执行，
    因此不改变任何位置。
    """
    n = len(seq)
    if n == 0:
        return seq
    k %= n
    for _ in range(k):
        first = seq[0]
        for i in range(1, n):
            seq[i - 1] = seq[i]
        seq[n - 1] = first
    return seq


def naive_rotate_left_copy(seq, k):
    """不修改入参的基线版本：在副本上逐位搬移，返回新 list。"""
    return naive_rotate_left(list(seq), k)


def expected_left(seq, k):
    """直接公式参考：result[i] = seq[(i+k) % n]，用于对拍。"""
    n = len(seq)
    if n == 0:
        return []
    k %= n
    return [seq[(i + k) % n] for i in range(n)]


class RotateEngine(object):
    """常驻旋转引擎：绑定一次 C 函数，缓冲可跨批复用。

    用法（服务端主路径）::

        eng = RotateEngine()
        buf = array.array("i", data)   # 入站边界落地一次
        k_norm = eng.rotate_buffer(buf, 5)
        # buf 即旋转结果，无额外堆分配
    """

    def __init__(self, algo="fast"):
        if algo not in _C_FN:
            raise ValueError("未知算法 %r，可选 %s" % (algo, ALGOS))
        self.algo = algo
        self._fn = _C_FN[algo]
        # 探针计数：每进入一次 C 内核 +1，供封送检查断言“每批恰好一次 C 调用”
        self.c_calls = 0
        self._orig_fn = self._fn

    def rotate_buffer(self, buf, k):
        """零拷贝原地旋转 array('i')；返回规范化后的 k。

        这是“转一次”计时的主口径：计时区间只含一次 ctypes C 调用。
        """
        if not isinstance(buf, array.array) or buf.typecode != "i":
            raise TypeError("rotate_buffer 需要 typecode='i' 的 array.array")
        self.c_calls += 1
        return self._fn(native_pointer(buf), len(buf), k)

    def rotate_list(self, seq, k):
        """list -> list 整批路径：两次批量封送 + 一次 C 调用，返回新 list。"""
        buf = array.array("i", seq)          # 封送 1：list 整块 -> 原生缓冲
        self.c_calls += 1
        self._fn(native_pointer(buf), len(buf), k)  # 唯一一次 C 内核入口
        return buf.tolist()                  # 封送 2：原生缓冲整块 -> list

    def rotate_copy(self, seq, k):
        """非原地 memcpy 路径：C 内两次 memcpy 到调用方输出缓冲。

        与原地内核结果一致；用于对照“整块拷贝”方案的速度与缓冲代价。
        """
        src = array.array("i", seq)
        dst = array.array("i", [0]) * len(src)
        self.c_calls += 1
        _LIB.rot_left_copy(native_pointer(src), native_pointer(dst),
                           len(src), k)
        return dst.tolist()


def rotate_left(seq, k, algo="fast"):
    """模块级便捷函数：list 进 list 出（两次批量封送）。"""
    return RotateEngine(algo=algo).rotate_list(seq, k)


if __name__ == "__main__":
    # 简单冒烟：python3 -I python/rotate_lab.py
    data = [1, 2, 3, 4, 5]
    eng = RotateEngine()
    print("engine:", ENGINE_ID)
    print("naive k=2:", naive_rotate_left_copy(data, 2))
    print("fast  k=2:", eng.rotate_list(data, 2))
    buf = array.array("i", data)
    print("buffer k=2 ret=%s:" % eng.rotate_buffer(buf, 2), list(buf))
    print("k=0  :", eng.rotate_list(data, 0))
    print("k=n  :", eng.rotate_list(data, len(data)))
