# -*- coding: utf-8 -*-
"""全规模扫描：从 2000 到 1_000_000 逐档验证两条硬指标。

指标：
  * n=2000 整批（零拷贝主路径）<= 30 us；
  * n=1_000_000 <= 40 ms；
  * 中间各档都正确、且耗时随 n 近似线性（radix 是 O(n)）。
每档多次迭代取中位数。
"""
import array
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1


def med_us(fn, repeat):
    fn()
    ts = []
    for _ in range(repeat):
        t0 = time.perf_counter_ns()
        fn()
        ts.append(time.perf_counter_ns() - t0)
    return statistics.median(ts) / 1000.0


def main():
    sizes = [2000, 5000, 10000, 20000, 50000, 100000, 200000, 500000, 1000000]
    sorter = perf1.BatchSorter(algorithm="radix")
    print(f"{'n':>10} | {'耗时(med)':>12} | {'每元素 ns':>9} | 正确性 | 预算判定")
    print("-" * 64)
    all_ok = True
    prev_per_elem = None
    for n in sizes:
        data = [(i * 37) % 1000 for i in range(n)]
        buf = array.array("i", data)
        src = array.array("i", data)
        repeat = max(5, 200000 // n)
        # 主路径：缓冲间批量装载 + 原地排序
        def run(buf=buf, src=src):
            buf[:] = src
            sorter.sort_buffer(buf)
        dt = med_us(run, repeat)
        correct = list(buf) == sorted(data)
        per_elem = dt * 1000.0 / n  # ns/元素
        # 预算：2k 看 30us；1M 看 40ms；中间档不设硬预算，仅记录
        if n == 2000:
            budget, ok = "30 us", dt <= 30
        elif n == 1000000:
            budget, ok = "40 ms", dt / 1000.0 <= 40
        else:
            budget, ok = "—", True
        all_ok = all_ok and ok and correct
        linear = ""
        if prev_per_elem is not None:
            ratio = per_elem / prev_per_elem
            linear = f" (x{ratio:.2f}/元素)"
        prev_per_elem = per_elem
        unit = "ms" if dt >= 1000 else "us"
        shown = f"{dt/1000.0:.3f} ms" if dt >= 1000 else f"{dt:.2f} us"
        print(f"{n:>10} | {shown:>12} | {per_elem:9.2f} | "
              f"{'✓' if correct else '✗':>3}     | {budget} {'✓达标' if ok else '✗超'}{linear}")
    print("-" * 64)
    print("总结：", "全部规模达标 ✓" if all_ok else "存在未达标项 ✗")


if __name__ == "__main__":
    main()
