# -*- coding: utf-8 -*-
"""排序题五条验收（Python/ctypes 侧）。

运行：python3 -I bench/bench_sort_fast.py   （先 make，造出 build/plain/libperf1.so）

题面五条：
  1. 送完之后是升序；
  2. 值与输入逐个相等（排序结果 == sorted(输入)，逐元素）；
  3. 重复值一个不少（额外用 array.count 核对重复值计数）；
  4. 全部相同时不花时间（27M/54M 全等单次耗时，阈值 1 s，相对 8 s 预算可忽略）；
  5. 27_000_000 与 54_000_000 两档单次调用都不超过 8 秒。

计时口径：每次只包住一次 C 调用（零拷贝 array('i') 缓冲，不含数据生成、
不含 Python 封送）；每个头条分布跑 3 次单调用并把三次读数全部打印，
判定用最坏一次，不做 best-of-N 取最小粉饰。
"""
import array
import ctypes
import gc
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))

import perf1  # noqa: E402

N27 = 27_000_000
N54 = 54_000_000
BUDGET_SEC = 8.0
EQUAL_BUDGET_SEC = 1.0

results = []


def record(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print("  [%s] %s %s" % ("PASS" if ok else "FAIL", name, detail))


def loadavg():
    try:
        with open("/proc/loadavg", encoding="ascii") as f:
            return f.read().strip()
    except OSError:
        return "?"


# 独立的升序 oracle：直接调仓库原有的 p1_is_sorted。
_is_sorted_c = perf1._LIB.p1_is_sorted
_is_sorted_c.argtypes = [perf1._I, perf1._SZ]
_is_sorted_c.restype = ctypes.c_int


def c_is_sorted(buf):
    ptr = ctypes.cast(buf.buffer_info()[0], perf1._I)
    return bool(_is_sorted_c(ptr, len(buf)))


def signed32(h):
    return h if h < 0x80000000 else h - 0x100000000


def gen_wide(n):
    """下标乘奇数常数模 2^32 是置换：n < 2^32 时生成值两两不同，
    覆盖整个 int32 域（含负数与极值附近），对应题面“全不相同最慢”。"""
    return array.array("i", (signed32((i * 2654435761) & 0xFFFFFFFF) for i in range(n)))


def gen_mostly(n):
    """92% 是同一个值 7，其余落在 [-1024,1023]，对应“大半相同最快”。"""
    def v(i):
        if i % 100 < 92:
            return 7
        return ((i * 2246822519) & 0x7FF) - 1024
    return array.array("i", (v(i) for i in range(n)))


def gen_equal(n):
    return array.array("i", [42]) * n


def gen_sorted(n):
    return array.array("i", range(n))


def gen_reverse(n):
    return array.array("i", range(n - 1, -1, -1))


def time_three_trials(base, use_entry="fast"):
    """三份独立拷贝，各做一次单调用；返回三次秒数。"""
    ts = []
    for _ in range(3):
        work = array.array("i", base)
        t0 = time.perf_counter()
        if use_entry == "fast":
            perf1.sort_fast_buffer(work)
        else:
            perf1.radix_sort_buffer(work)
        ts.append(time.perf_counter() - t0)
    return ts


def exact_against_sorted(base, work):
    """与 sorted(base) 生成的 int32 参考数组做 C 级逐元素相等比较。"""
    ref = array.array("i", sorted(base))
    ok = (work == ref) and len(work) == len(ref) == len(base)
    del ref
    return ok


def check_scale(n, full_exact_dists):
    print("\n" + "=" * 72)
    print("规模 n = %d（%.0f M）  load: %s" % (n, n / 1e6, loadavg()))
    scale_worst = 0.0
    equal_max = 0.0

    # ---- wide：全不相同，最慢档；两档都做精确多重集比对 ----
    print("-- 分布 wide-distinct（全 int32、两两不同）")
    base = gen_wide(n)
    ts = time_three_trials(base)
    scale_worst = max(scale_worst, max(ts))
    work = array.array("i", base)
    perf1.sort_fast_buffer(work)
    asc = c_is_sorted(work)
    exact = exact_against_sorted(base, work)
    print("   单次秒数: %.3f / %.3f / %.3f（最坏 %.3f）" % (*ts, max(ts)))
    record("升序", asc, "p1_is_sorted=1")
    record("值与输入逐个相等+重复不丢", exact, "与 sorted(input) 逐元素相等")
    record("27M/54M 时限(wide)", max(ts) <= BUDGET_SEC,
           "最坏单调用 %.3f s <= %.1f s" % (max(ts), BUDGET_SEC))
    del base, work
    gc.collect()

    # ---- mostly：大半相同；27M 精确比对，两档都核对公共值计数 ----
    print("-- 分布 mostly-same（92% 为 7）")
    base = gen_mostly(n)
    common_count = base.count(7)
    ts = time_three_trials(base)
    scale_worst = max(scale_worst, max(ts))
    work = array.array("i", base)
    perf1.sort_fast_buffer(work)
    asc = c_is_sorted(work)
    dup_ok = work.count(7) == common_count and len(work) == n
    exact = exact_against_sorted(base, work) if n == N27 or "mostly" in full_exact_dists else True
    print("   单次秒数: %.3f / %.3f / %.3f（最坏 %.3f）；7 的个数 %d->%d"
          % (*ts, max(ts), common_count, work.count(7)))
    record("升序", asc)
    record("重复值一个不少", dup_ok, "公共值计数保持 %d" % common_count)
    if exact is not True:
        record("mostly 与参考逐元素相等", exact)
    record("时限(mostly)", max(ts) <= BUDGET_SEC, "最坏 %.3f s" % max(ts))
    del base, work
    gc.collect()

    # ---- equal：全部相同，第 4 条 ----
    print("-- 分布 all-equal（全为 42）")
    base = gen_equal(n)
    ts = time_three_trials(base)
    equal_max = max(equal_max, max(ts))
    work = array.array("i", base)
    perf1.sort_fast_buffer(work)
    asc = c_is_sorted(work)
    dup_ok = work.count(42) == n
    print("   单次秒数: %.4f / %.4f / %.4f（最坏 %.4f）" % (*ts, max(ts)))
    record("全等仍升序", asc)
    record("全等元素一个不少", dup_ok, "count(42)=%d" % work.count(42))
    record("全部相同时不花时间", max(ts) <= EQUAL_BUDGET_SEC,
           "最坏单调用 %.4f s <= %.0f s" % (max(ts), EQUAL_BUDGET_SEC))
    scale_worst = max(scale_worst, max(ts))
    del base, work
    gc.collect()

    # ---- sorted / reverse 形态（只计时+升序，便宜） ----
    for name, gen in (("sorted", gen_sorted), ("reverse", gen_reverse)):
        base = gen(n)
        ts = time_three_trials(base)
        scale_worst = max(scale_worst, max(ts))
        work = array.array("i", base)
        perf1.sort_fast_buffer(work)
        record("%s 形态升序且限时" % name,
               c_is_sorted(work) and max(ts) <= BUDGET_SEC,
               "最坏 %.3f s" % max(ts))
        del base, work
        gc.collect()

    return scale_worst, equal_max


def check_binding_paths():
    """旧 list 封送路径、kind=fast、以及被改写的 p1_radix_sort 入口。"""
    print("\n" + "=" * 72)
    print("绑定路径与中小规模对拍（ctypes list 路径）")
    rng_state = [123456789]

    def rnd():
        rng_state[0] = (rng_state[0] * 1103515245 + 12345) & 0xFFFFFFFF
        return rng_state[0]

    patterns = [
        [3, 1, 2],
        list(range(1000, 0, -1)),
        [7] * 500 + [1] * 500 + [7] * 500,
        [signed32(rnd()) for _ in range(20000)],
        [rnd() % 7 - 3 for _ in range(50000)],
        [-2 ** 31, 2 ** 31 - 1, 0, -1, 1, -2 ** 31, 2 ** 31 - 1],
    ]
    for idx, data in enumerate(patterns):
        ref = sorted(data)
        got_fast = perf1.sort("fast", list(data))
        got_radix = perf1.sort("radix", list(data))
        got_new = perf1.sort_fast(list(data))
        ok = got_fast == ref and got_radix == ref and got_new == ref
        record("list 路径对拍#%d(n=%d)" % (idx, len(data)), ok,
               "fast/radix/sort_fast 三条路径均等于 sorted")


def main():
    print("perf1 库:", perf1._LIB._name)
    print("fast cutoff:", perf1.fast_cutoff())
    check_binding_paths()

    w27, e27 = check_scale(N27, set())
    w54, e54 = check_scale(N54, set())

    print("\n" + "=" * 72)
    print("五条验收汇总（判定取所有单调用的最坏读数）")
    gates = [
        ("1 送完是升序", all(ok for name, ok, _ in results if "升序" in name or "形态" in name or "全等仍升序" in name)),
        ("2 值与输入逐个相等", all(ok for name, ok, _ in results if "逐个相等" in name or "对拍" in name or "逐元素相等" in name)),
        ("3 重复值一个不少", all(ok for name, ok, _ in results if "重复" in name or "计数" in name or "一个不少" in name)),
        ("4 全部相同时不花时间", e27 <= EQUAL_BUDGET_SEC and e54 <= EQUAL_BUDGET_SEC),
        ("5 27M/54M 单次均 <= 8 s", w27 <= BUDGET_SEC and w54 <= BUDGET_SEC),
    ]
    for name, ok in gates:
        print("  %-28s %s" % (name, "PASS" if ok else "FAIL"))
    print("  实测最坏单调用：27M=%.3f s  54M=%.3f s；全等最坏：27M=%.4f s 54M=%.4f s"
          % (w27, w54, e27, e54))

    all_ok = all(ok for _, ok, _ in results) and all(ok for _, ok in gates)
    print("\nBENCH_SORT_FAST PY RESULT: %s" % ("PASS" if all_ok else "FAIL"))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
