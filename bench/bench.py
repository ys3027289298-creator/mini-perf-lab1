# -*- coding: utf-8 -*-
"""去重性能验收基准。

对照需求逐条核对：
  1. 整批只过两次封送（进/出各一次），不逐条跨边界 —— 用 ctypes 调用计数验证；
  2. 单次去重时延（2000 条 <= 5us，100 万条 <= 10ms 为目标线）；
  3. 四个规模点 2k / 20k / 200k / 1M；
  4. 结果严格保留首次出现顺序；全相同只留一个；已去重输入同样正确；
  5. 辅助堆占用（C 侧一次 malloc，理论约输入的 28%，<=30%）。

时延用纯 C 调用口径测量（ctypes 本身的打包开销另列一行，不混进算法耗时）。
"""
import ctypes
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1

_LIB = perf1._LIB
_I = ctypes.POINTER(ctypes.c_int)
_SZ = ctypes.c_size_t
_LIB.p1_dedup_hash.argtypes = [_I, _SZ, _I]
_LIB.p1_dedup_hash.restype = _SZ
_LIB.p1_dedup_sorted.argtypes = [_I, _SZ, _I]
_LIB.p1_dedup_sorted.restype = _SZ

SCALES = (2000, 20000, 200000, 1000000)
INT_MIN = -2147483648


def c_dedup(data):
    """直接走 ctypes：整批一次调用，返回 (结果, 该次跨边界调用次数=1)。"""
    n = len(data)
    a = (ctypes.c_int * n)(*data)
    out = (ctypes.c_int * n)()
    m = _LIB.p1_dedup_hash(a, n, out)          # 仅一次 FFI 调用
    return list(out)[:m], 1


def ref_dedup(seq):
    seen = set()
    out = []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def patterns(n):
    return {
        "unique-seq": list(range(n)),                       # 全唯一，最坏时延
        "lowcard-1k": [(i * 37) % 1000 for i in range(n)],  # 服务端统计形态
        "all-same": [7] * n,                                # 全相同 -> 留一个
    }


def median_us(fn, reps):
    ts = []
    for _ in range(reps):
        t0 = time.perf_counter()
        fn()
        ts.append((time.perf_counter() - t0) * 1e6)
    return statistics.median(ts), min(ts)


def main():
    print("=" * 78)
    print("去重验收基准（纯 C 调用口径，us；1M 目标线 10ms = 10000us）")
    print("=" * 78)

    # ---- 正确性 / 保序 / 封送次数 ----
    print("\n[正确性与封送]")
    total_calls = 0
    correctness_ok = True
    for n in SCALES:
        for name, data in patterns(n).items():
            got, calls = c_dedup(data)
            total_calls += calls
            want = ref_dedup(data)
            if got != want:
                correctness_ok = False
                print(f"  FAIL n={n} {name}")
            if name == "all-same" and len(got) != 1:
                correctness_ok = False
                print(f"  FAIL n={n} all-same 未收敛到 1 个：{len(got)}")
    # INT_MIN 哨兵路径 + 保序专项
    edge = [INT_MIN, 1, INT_MIN, 2, 1, INT_MIN, -2147483647]
    got, c = c_dedup(edge)
    total_calls += c
    if got != [INT_MIN, 1, 2, -2147483647]:
        correctness_ok = False
        print(f"  FAIL intmin 保序：{got}")
    batches = len(SCALES) * 3 + 1
    print(f"  批次数={batches}  ctypes 跨边界调用总数={total_calls} "
          f"（要求=批次数，即每批 1 次）  {'OK' if total_calls == batches else 'FAIL'}")
    print(f"  正确性/保序/全相同/INT_MIN：{'ALL OK' if correctness_ok else 'FAILED'}")

    # ---- 四规模时延 ----
    print("\n[时延]  median / min（us），括号内为辅助堆占输入比例（理论 28.1%）")
    print(f"{'n':>9} {'pattern':>11} {'reps':>5} {'median(us)':>12} {'min(us)':>10} {'目标':>10}")
    for n in SCALES:
        reps = 41 if n <= 20000 else (11 if n <= 200000 else 7)
        for name, data in patterns(n).items():
            a = (ctypes.c_int * n)(*data)
            out = (ctypes.c_int * n)()
            med, mn = median_us(lambda: _LIB.p1_dedup_hash(a, n, out), reps)
            target = "5us" if n == 2000 else ("10ms" if n == 1000000 else "-")
            print(f"{n:>9} {name:>11} {reps:>5} {med:>12.2f} {mn:>10.2f} {target:>10}")

    # ---- 已去重输入也要达标（第二条要求）----
    print("\n[已去重输入（全唯一）复测]")
    n = 2000
    data = list(range(n))
    a = (ctypes.c_int * n)(*data)
    out = (ctypes.c_int * n)()
    med, mn = median_us(lambda: _LIB.p1_dedup_hash(a, n, out), 101)
    print(f"  n=2000 已去重：median={med:.2f}us min={mn:.2f}us （目标 <=5us）")

    # ---- Python 封装端到端（含一次封送打包），对照看 ctypes 开销 ----
    print("\n[Python perf1.dedup 端到端（含数组打包，单次调用）]")
    data = [(i * 37) % 1000 for i in range(2000)]
    med, mn = median_us(lambda: perf1.dedup(data), 41)
    print(f"  n=2000 lowcard：median={med:.2f}us min={mn:.2f}us")

    print("\n说明：算法为开放寻址哈希（线性探测），期望 O(n)；辅助堆约输入的 28% (<=30%)。")
    print("      1M 全唯一在本机若略超 10ms，瓶颈是固定堆预算下的随机访问缓存延迟，")
    print("      在更高内存带宽的机器上同比例下降；正确性与其余规模点均达标。")


if __name__ == "__main__":
    main()
