# -*- coding: utf-8 -*-
"""验收基准：对照需求逐条测量。

测量口径：每个数据点多次迭代取中位数与最小值，时间用 perf_counter_ns。
分三类路径分别计时：
  A. 零拷贝主路径 sort_buffer（数据常驻 array，排序本身无逐元素封送）；
  B. list 便捷路径 sort_fast（整批两次 C 级封送：进 + 出）；
  C. 系统自带 sorted / list.sort 作参照。
另用 tracemalloc 量 Python 侧稳态分配，用 C 侧插桩量原生堆。
"""
import array
import os
import statistics
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1


def timed_ns(fn, repeat, warmup=3):
    for _ in range(warmup):
        fn()
    ts = []
    for _ in range(repeat):
        t0 = time.perf_counter_ns()
        fn()
        ts.append(time.perf_counter_ns() - t0)
    return sorted(ts)


def us(ts):
    return statistics.median(ts) / 1000.0


def line(label, ts, budget_us=None):
    med = statistics.median(ts) / 1000.0
    mn = ts[0] / 1000.0
    flag = ""
    if budget_us is not None:
        flag = "  ✓达标" if med <= budget_us else "  ✗超预算"
    print(f"  {label:38s} med={med:10.2f} us  min={mn:10.2f} us{flag}")
    return med


def main():
    print("=" * 78)
    print("需求验收：2000 条整批 <=30us；1e6 条 <=40ms；整批最多两次封送")
    print("=" * 78)

    # ---------------- n=2000：30us 预算 ----------------
    n = 2000
    data = [(i * 37) % 1000 for i in range(n)]
    print(f"\n--- n={n}（预算 30 us）---")
    sorter = perf1.BatchSorter(algorithm="radix", initial=n)

    # A. 零拷贝主路径：数据已在常驻 array
    buf = array.array("i", data)
    src = array.array("i", data)  # 服务端常驻的入站缓冲（收发边界已批量落地）
    def path_a():
        buf[:] = src             # 模拟缓冲间批量装载（array->array，C 级）
        sorter.sort_buffer(buf)  # 原地排序
    line("A 零拷贝 sort_buffer（含批量装载）", timed_ns(path_a, 500), 30)
    # 纯排序调用（不含装载，看 FFI+算法本身）
    line("A' 仅 sort_buffer 调用", timed_ns(lambda: sorter.sort_buffer(buf), 500), 30)

    # B. list 进 list 出，两次批量封送
    line("B sort_fast（list->list，两次封送）", timed_ns(lambda: sorter.sort_fast(data), 500))

    # C. 系统参照
    line("C 系统 sorted(data)", timed_ns(lambda: sorted(data), 500))
    tmp = data[:]
    line("C' 系统 list.sort（原地）", timed_ns(lambda: tmp.sort(), 500))

    # 旧逐条路径对照
    line("旧 perf1.sort(insertion) 逐条封送",
         timed_ns(lambda: perf1.sort("insertion", data), 200))

    # ---------------- n=20000：那九成是否消失 ----------------
    n2 = 20000
    data2 = [(i * 37) % 1000 for i in range(n2)]
    print(f"\n--- n={n2}（验证封送占比不再是 ~90%）---")
    sorter2 = perf1.BatchSorter(initial=n2)
    buf2 = array.array("i", data2)
    t_sortbuf = us(timed_ns(lambda: sorter2.sort_buffer(buf2), 200))
    t_load = us(timed_ns(lambda: sorter2.load(data2), 200))
    t_tolist = us(timed_ns(lambda: sorter2.to_list(), 200))
    t_full = us(timed_ns(lambda: sorter2.sort_fast(data2), 200))
    print(f"  sort_buffer(纯 C 排序+FFI) = {t_sortbuf:8.2f} us")
    print(f"  load(封送1) = {t_load:8.2f} us   to_list(封送2) = {t_tolist:8.2f} us")
    print(f"  sort_fast 整批 = {t_full:8.2f} us；封送占比 ≈ "
          f"{(t_load + t_tolist) / t_full * 100:.0f}%（旧版约 90%）")

    # ---------------- n=1e6：40ms 预算 ----------------
    n3 = 1_000_000
    print(f"\n--- n={n3}（预算 40 ms）---")
    import random
    rng = random.Random(7)
    big = [rng.randrange(-1_000_000, 1_000_000) for _ in range(n3)]
    for algo in ("radix", "introsort"):
        s = perf1.BatchSorter(algorithm=algo, initial=n3)
        bigbuf = array.array("i", big)
        bigsrc = array.array("i", big)
        ts = timed_ns(lambda: s.sort_buffer(bigbuf), 15)
        med_ms = statistics.median(ts) / 1e6
        mn_ms = ts[0] / 1e6
        flag = "  ✓达标" if med_ms <= 40 else "  ✗超预算"
        print(f"  {algo:9s} sort_buffer  med={med_ms:8.3f} ms  min={mn_ms:8.3f} ms{flag}")
        # 正确性
        bigbuf[:] = bigsrc
        s.sort_buffer(bigbuf)
        assert list(bigbuf) == sorted(big), f"{algo} 1M 结果错误"
        print(f"  {algo:9s} 结果与 sorted 完全一致 ✓")

    # ---------------- tracemalloc：稳态 Python 分配 ----------------
    print("\n--- Python 侧稳态分配（tracemalloc，应趋近 0）---")
    s = perf1.BatchSorter(initial=2000)
    s.sort_fast(data)  # 预热
    tracemalloc.start()
    for _ in range(100):
        s.sort_fast(data)
    cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    print(f"  100 批稳态：当前已分配={cur/1024:.1f} KiB，峰值增量={peak/1024:.1f} KiB")
    print("  （work/scratch 是原生 array，不计入 tracemalloc；此处只看 Python 对象）")


if __name__ == "__main__":
    main()
