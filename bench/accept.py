# -*- coding: utf-8 -*-
"""perf lab 2 五条门的 Python/ctypes 交叉验收。

权威五门（含 malloc 堆插桩）在 C 侧：`make accept`（bench/accept.c）。
本脚本从 Python 侧验证同一条 `p1_fast_sort` 经 ctypes 零拷贝路径：
  * 门 1：多分布 × 两档规模，结果与内置 sorted 逐元素相等且升序；
  * 门 2：全相同输入排序后与原数组逐个相等；
  * 门 3/4：array('i') 常驻原生缓冲 + from_buffer 零拷贝，
    只对 C 排序调用计时，中位数摊到每条 <= 10 ns。
计时口径与 C 验收一致：warmup + 多次迭代取中位数/最小值，
每轮在计时区外把主数据整块拷回工作缓冲。

退出码非 0 表示有门未过。用 `python3 -I bench/accept.py` 运行。
"""
import array
import ctypes
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1  # noqa: E402

LIMIT_NS_PER_ELEM = 10.0
fails = 0


def check(cond, msg):
    global fails
    print(("  PASS " if cond else "  FAIL ") + msg)
    if not cond:
        fails += 1


def gen(n, pat):
    """与 bench/accept.c 同构的分布（Python 侧用独立 RNG 复现思路）。"""
    if pat == 0:  # 全范围随机 int32（含负数）
        rng = random.Random(20261211)
        return [rng.getrandbits(32) - (1 << 31) for _ in range(n)]
    if pat == 1:  # 仓库 bench 经典模式
        return [(i * 37) % 1000 for i in range(n)]
    if pat == 2:
        rng = random.Random(7)
        return [rng.randrange(-500_000, 500_000) for _ in range(n)]
    if pat == 3:
        return [20261211] * n
    if pat == 4:
        return [n - i for i in range(n)]
    if pat == 5:
        rng = random.Random(11)
        return [rng.randrange(4) for _ in range(n)]
    if pat == 6:
        return [((i * 37) % 100) - 50 for i in range(n)]
    rng = random.Random(13)
    return [rng.randrange(100_000) for _ in range(n)]


PAT_NAMES = ["rand32", "lab_i37%1000", "rand±50万", "全相同",
             "逆序", "rand0..3", "lab_±50", "rand0..10万"]


def median_ns_call(ptr, buf, src, n, reps, warmup):
    for _ in range(warmup):
        buf[:] = src
        perf1._LIB.p1_fast_sort(ptr, n)
    ts = []
    for _ in range(reps):
        buf[:] = src  # 计时区外的整块批量装载
        t0 = time.perf_counter_ns()
        perf1._LIB.p1_fast_sort(ptr, n)
        ts.append(time.perf_counter_ns() - t0)
    ts.sort()
    return ts[len(ts) // 2], ts[0]


def main():
    print("=" * 78)
    print("Python/ctypes 零拷贝交叉验收：p1_fast_sort（门 1/2/3/4）")
    print("=" * 78)

    # ---- 门 1 + 门 2：正确性（含两个性能规模） ----
    for n in (0, 1, 2, 3, 31, 32, 33, 64, 4100, 380000):
        for pat in range(8):
            data = gen(n, pat)
            buf = array.array("i", data)
            perf1.sort_buffer(buf)
            got = list(buf)
            ok = got == sorted(data)
            if not ok:
                check(False, f"门1 正确性 n={n} pat={PAT_NAMES[pat]}")
        check(True, f"门1 n={n} 8 种分布与 sorted 逐元素相等")

    for n in (4100, 380000):
        for val in (0, 7, -1, 0x7FFFFFFF):
            data = [val] * n
            buf = array.array("i", data)
            orig = array.array("i", data)
            perf1.sort_buffer(buf)
            if list(buf) != list(orig):
                check(False, f"门2 全相同恒等 n={n} val={val}")
    check(True, "门2 全相同输入（4100/380000 × 4 值）输出与原输入逐个相等")

    # ---- 门 3 / 门 4：零拷贝计时，最差分布中位数判定 ----
    for n, reps, warmup, gate_us in ((4100, 300, 10, 41.0),
                                      (380000, 60, 5, 3800.0)):
        print(f"\n--- n={n}（门限 {gate_us:.0f} us，{reps} 次中位数）---")
        worst = 0.0
        for pat in range(8):
            data = gen(n, pat)
            src = array.array("i", data)
            buf = array.array("i", data)
            ptr = (ctypes.c_int * n).from_buffer(buf) if n else None
            med_ns, min_ns = median_ns_call(ptr, buf, src, n, reps, warmup)
            med_e = med_ns / n
            min_e = min_ns / n
            worst = max(worst, med_e)
            print(f"  {PAT_NAMES[pat]:14s} med={med_ns/1000:9.3f} us "
                  f"({med_e:6.2f} ns/条)  min={min_e:6.2f} ns/条 "
                  f"{'✓' if med_e <= LIMIT_NS_PER_ELEM else '✗'}")
        ok = worst <= LIMIT_NS_PER_ELEM
        check(ok, f"门{'3' if n == 4100 else '4'} n={n} 最差分布中位数 "
                  f"{worst:.2f} ns/条 <= 10")

    # ---- 便捷 list 路径（两次批量封送）只作信息展示，不参与门判 ----
    data = gen(4100, 0)
    t0 = time.perf_counter_ns()
    out = perf1.fast_sort(data)
    dt = time.perf_counter_ns() - t0
    print(f"\n[信息] fast_sort(list->list) n=4100 端到端 {dt/1000:.1f} us "
          f"（含 array 批量构造 + list 回读；门 3 只压 C 排序段）")
    check(out == sorted(data), "fast_sort(list) 便捷路径结果正确")

    print("\n" + "=" * 78)
    if fails:
        print(f"Python 交叉验收：{fails} 项失败")
        return 1
    print("Python 交叉验收全部通过（门 5 堆口径以 `make accept` C 插桩为准）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
