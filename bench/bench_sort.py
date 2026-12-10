# -*- coding: utf-8 -*-
"""
排序五条验收线的分档基准（以 `python3 -I bench/bench_sort.py` 运行）：

  1. 输出升序；
  2. 已升序输入，输出与原输入逐个相等（恒等）；
  3. 1500 条 <= 18 us；
  4. 160000 条 <= 2 ms；
  5. 排序期间原生堆峰值 <= 500 KiB。

计时口径：预热后多次迭代，报告中位数与最小值（perf_counter_ns）。
正确性逐档对照 Python sorted；堆口径在 C 侧由 tests/test_sort_alloc.c 的
malloc/free 拦截单独核查，这里同时用常驻缓冲容量给出工程侧上界。
"""
import array
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1  # noqa: E402

# 需求里的硬预算
BUDGET_1500_US = 18.0
BUDGET_160K_US = 2000.0
HEAP_LIMIT_KB = 500.0


def gen(n, seed=20261211, narrow=False):
    rng = random.Random(seed)
    if narrow:
        return array.array("i", (rng.randint(0, 999) for _ in range(n)))
    return array.array("i", (rng.randint(-(2 ** 31), 2 ** 31 - 1) for _ in range(n)))


def timed_us(fn, repeat, warmup=5):
    for _ in range(warmup):
        fn()
    samples = []
    for _ in range(repeat):
        t0 = time.perf_counter_ns()
        fn()
        samples.append((time.perf_counter_ns() - t0) / 1000.0)
    return sorted(samples)


def gate(med, budget):
    return "PASS(<=%.0fus)" % budget if med <= budget else "FAIL(>%.0fus)" % budget


def main():
    print("=" * 74)
    print("排序五条验收线（C: p1_sort_fast，LSD 基数 + 有界分块 + 缓冲归并）")
    print("=" * 74)

    sorter = perf1.FastSorter()

    # 需求 1 + 2：正确性与有序恒等，多规模、多分布
    print("\n[需求1/2] 升序 & 有序输入恒等")
    correctness_ok = True
    identity_ok = True
    for n in (1500, 3000, 160000):
        for narrow in (False, True):
            data = gen(n, narrow=narrow)
            buf = array.array("i", data)
            sorter.sort_buffer(buf)
            if list(buf) != sorted(data):
                correctness_ok = False
            # 再排一次已升序的结果，必须逐元素不变
            before = list(buf)
            sorter.sort_buffer(buf)
            if list(buf) != before:
                identity_ok = False
    print("  升序正确（对照 sorted）：%s" % ("OK" if correctness_ok else "BAD"))
    print("  有序输入逐个恒等：      %s" % ("OK" if identity_ok else "BAD"))

    # 需求 3 + 4：耗时分档
    print("\n[需求3/4] 耗时分档（中位数 / 最小值，单位 us）")
    print("  %-10s %12s %12s %s" % ("n", "median", "min", "预算判定"))
    all_time_ok = True
    for n, repeat, budget in (
        (1500, 500, BUDGET_1500_US),
        (3000, 500, None),
        (160000, 100, BUDGET_160K_US),
    ):
        data = gen(n)
        buf = array.array("i", data)
        samples = timed_us(lambda: sorter.sort_buffer(buf), repeat)
        # 每次迭代前还原，保证排的是同一份未排序数据
        def reset_and_sort(b=buf, d=data):
            b[:] = d
            sorter.sort_buffer(b)
        samples = timed_us(reset_and_sort, repeat)
        med = statistics.median(samples)
        mn = samples[0]
        verdict = "—" if budget is None else gate(med, budget)
        if budget is not None and med > budget:
            all_time_ok = False
        print("  %-10d %12.2f %12.2f %s" % (n, med, mn, verdict))

    # 偏斜分布（高字节恒定）单独看一眼，确认分块归并路径不退化
    skew = gen(160000, narrow=True)
    sbuf = array.array("i", skew)
    skew_samples = timed_us(lambda: (sbuf.__setitem__(slice(None), skew),
                                     sorter.sort_buffer(sbuf)), 50)
    print("  160k 窄范围(偏斜) median=%8.2f us，结果正确=%s"
          % (statistics.median(skew_samples), list(sbuf) == sorted(skew)))

    # 需求 5：堆峰值。工程侧上界 = 常驻 scratch 容量 * 4B
    scratch_bytes = sorter._cap * array.array("i").itemsize
    print("\n[需求5] 原生堆峰值")
    print("  FastSorter 常驻 scratch 容量 = %d int = %.1f KiB（硬上限 %d int ≈ 312.5 KiB）"
          % (sorter._cap, scratch_bytes / 1024.0, perf1._SORT_FAST_SCRATCH_CAP))
    print("  注入缓冲版本排序内零 malloc；自管理版本单次分配 <= 312.5 KiB")
    heap_ok = scratch_bytes <= HEAP_LIMIT_KB * 1024 and \
        perf1._SORT_FAST_SCRATCH_CAP * 4 <= HEAP_LIMIT_KB * 1024
    print("  堆峰值 <= 500 KiB：%s（精确口径见 make test 的 test_sort_alloc）"
          % ("OK" if heap_ok else "BAD"))

    print("\n" + "=" * 74)
    overall = correctness_ok and identity_ok and all_time_ok and heap_ok
    print("总判定：%s" % ("五条全部在线内 ✅" if overall else "存在未达标项 ❌"))
    print("=" * 74)


if __name__ == "__main__":
    main()
