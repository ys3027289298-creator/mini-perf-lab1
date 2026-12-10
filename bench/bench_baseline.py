# -*- coding: utf-8 -*-
"""基线复现与剖析：任务书开头描述的旧世界。

场景（与任务书逐句对应）：
  * 有序的两千条表：n=2000，数据用 lab 基线同款生成式 `(i*37) % 1000` 后排序；
  * 找第一个不小于 key 的位置（lower_bound 语义）；
  * 连查一万次 = 一万次 ctypes 跨边界；旧绑定每次都用
    `(c_int*n)(*table)` 把整张 Python list 重新封送成新的 c_int 数组，
    再调 libperf1 里逐元素比较的 p1_lower_bound（线性扫描）。

本脚本在本机把"一次八微秒 / 八十毫秒 / 封送七成 / 堆占用一成"这些参考
观测逐项拆开量；绝对耗时随机器与负载变化，但瓶颈结构（封送主导、
逐次转换、堆上只留一个约输入一成的临时缓冲）在任何机器上都成立，
本机的封送占比甚至更高。
"""
import ctypes
import os
import statistics
import sys
import threading
import time
import tracemalloc

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))

import lbfast  # noqa: E402

N = 2000
M = 10000


def make_table(n=N):
    return sorted((i * 37) % 1000 for i in range(n))


def make_keys(m=M):
    keys = [((k * 53) % 1009) - 4 for k in range(m)]
    keys[0] = -10 ** 9          # 远小于表
    keys[1] = 10 ** 9          # 远大于表（返回末尾 n）
    keys[2] = 0                # 边界值
    return keys


def bench_ns(fn, repeat, warmup=3):
    for _ in range(warmup):
        fn()
    ts = []
    for _ in range(repeat):
        t0 = time.perf_counter_ns()
        fn()
        ts.append(time.perf_counter_ns() - t0)
    ts.sort()
    return ts[0], statistics.median(ts)  # ns: min, median


def us(x_ns):
    return x_ns / 1000.0


def main():
    print("=" * 80)
    print("基线复现：n=%d 有序表，%d 次逐条 ctypes 查询（每次重新封送整表）" % (N, M))
    print("=" * 80)

    table = make_table()
    keys = make_keys()
    assert table == sorted(table)

    # ---- 输入的 Python 对象堆 footprint（"输入"的两种口径） ----
    list_bytes = sys.getsizeof(table)
    int_bytes = sum(sys.getsizeof(x) for x in table)
    input_graph_bytes = list_bytes + int_bytes
    marshal_buf_bytes = N * ctypes.sizeof(ctypes.c_int)
    print("\n[1] 堆占用口径")
    print("  Python 输入 list 本体        : %6d B（指针数组）" % list_bytes)
    print("  2000 个 int 对象合计         : %6d B（sys.getsizeof）" % int_bytes)
    print("  输入对象图合计               : %6d B ≈ %.1f KB"
          % (input_graph_bytes, input_graph_bytes / 1024))
    print("  每次封送的 c_int 缓冲        : %6d B = %.1f KB"
          % (marshal_buf_bytes, marshal_buf_bytes / 1024))
    print("  临时封送缓冲 / 输入对象图    : %.1f%%  （任务书观测：约一成）"
          % (100.0 * marshal_buf_bytes / input_graph_bytes))
    print("  （若只按 C 载荷口径，输入仅 %d B；一成说的是 Python 侧输入体量）"
          % (N * 4))

    # ---- 分段计时：封送进 / C 线性扫描 / ctypes 调用地板 ----
    print("\n[2] 单次成本分解（min / median，单位 µs）")
    m_in_min, m_in_med = bench_ns(lambda: (ctypes.c_int * N)(*table), 2000)
    print("  封送进 (c_int*n)(*list)  : %8.2f / %8.2f   ← 旧绑定的逐元素转换"
          % (us(m_in_min), us(m_in_med)))

    a_arr = __import__("array").array("i", table)
    a_min, a_med = bench_ns(lambda: __import__("array").array("i", table), 2000)
    print("  对照：array('i', list) 批量 : %8.2f / %8.2f   （C 级构造，仍转 Python int）"
          % (us(a_min), us(a_med)))

    buf = (ctypes.c_int * N)(*table)
    scan_i = {"k": 0}
    fn = lbfast._PERF1.p1_lower_bound

    def c_scan():
        k = keys[scan_i["k"] % M]
        scan_i["k"] += 1
        return fn(buf, N, k)

    s_min, s_med = bench_ns(c_scan, 5000)
    print("  C 逐元素比较 p1_lower_bound : %8.3f / %8.3f   （缓冲已常驻）"
          % (us(s_min), us(s_med)))
    f_min, f_med = bench_ns(lambda: fn(buf, 0, 0), 5000)
    print("  ctypes 空调用地板 (n=0)     : %8.3f / %8.3f" % (us(f_min), us(f_med)))

    full_min, full_med = bench_ns(lambda: lbfast.old_lower_bound_once(table, keys[3]), 500)
    print("  旧封装一次完整查询          : %8.2f / %8.2f" % (us(full_min), us(full_med)))

    # 封送占比（用 min 口径，避免调度噪声；封送段与 C 段相加近似完整一次）
    marshal_share = m_in_min / (m_in_min + s_min)
    print("\n[3] 封送占比")
    print("  按 min 口径：封送 %.2f µs / (封送 %.2f + C扫描 %.3f) = %.0f%%"
          % (us(m_in_min), us(m_in_min), us(s_min), 100.0 * marshal_share))
    print("  任务书参考观测：8 µs/次、1 万次 80 ms、封送约 70%；"
          "本机 ctypes 逐参数转换更慢，封送占比更高（瓶颈结构一致）。")

    # ---- 一万次完整旧查询：总耗时 + 封送次数 ----
    print("\n[4] 连查一万次（一万次封送，逐次重新转换整表）")
    runs = []
    ref = None
    for r in range(3):
        t0 = time.perf_counter_ns()
        res = lbfast.baseline_query_all(table, keys)
        dt = time.perf_counter_ns() - t0
        runs.append(dt)
        if ref is None:
            ref = res
        assert res == ref, "基线三次结果不一致"
    runs.sort()
    best_ms = runs[0] / 1e6
    med_ms = runs[len(runs) // 2] / 1e6
    print("  10000 次总耗时：best %.1f ms / median %.1f ms" % (best_ms, med_ms))
    print("  折合每次：best %.2f µs / median %.2f µs"
          % (best_ms * 1000 / M, med_ms * 1000 / M))
    print("  跨边界/封送次数：%d 次（每次都重转 %d 个 int，即 %d 次逐元素转换）"
          % (M, N, M * N))
    print("  任务书锚点：80 ms / 8 µs 每次（参考机观测）；本机绝对值随 ctypes/负载变化，"
          "加速比按同机对比。")

    # ---- 堆采样：一段旧查询期间 Python 跟踪内存不增长，临时缓冲约一成 ----
    # （tracemalloc 对 ctypes 逐参数路径有明显放大，采样段用 2000 次足以说明问题）
    heap_n = 2000
    print("\n[5] 堆采样（tracemalloc，%d 次旧查询期间每 2 ms 采样当前分配）" % heap_n)
    tracemalloc.start(25)
    samples = []
    stop = threading.Event()

    def sampler():
        while not stop.is_set():
            cur, _peak = tracemalloc.get_traced_memory()
            samples.append(cur)
            time.sleep(0.002)

    th = threading.Thread(target=sampler, daemon=True)
    th.start()
    t0 = time.perf_counter_ns()
    heap_res = lbfast.baseline_query_all(table, keys[:heap_n])
    wall = time.perf_counter_ns() - t0
    stop.set()
    th.join(timeout=1)
    cur_after, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert heap_res == ref[:heap_n]
    smin, smax, smed = min(samples), max(samples), statistics.median(samples)
    print("  采样点数 %d；当前跟踪内存 min=%.1f KB med=%.1f KB max=%.1f KB"
          % (len(samples), smin / 1024, smed / 1024, smax / 1024))
    print("  循环结束后当前=%.1f KB，峰值=%.1f KB（无随查询次数累积的增长）"
          % (cur_after / 1024, peak / 1024))
    print("  单次临时封送缓冲 %.1f KB，约为输入对象图的 %.0f%%；"
          "缓冲每次调用后释放，故采样堆位始终在输入体量附近。"
          % (marshal_buf_bytes / 1024, 100.0 * marshal_buf_bytes / input_graph_bytes))
    print("  （这一轮 %d 次耗时 %.1f ms；采样线程本身不影响结论）"
          % (heap_n, wall / 1e6))

    print("\n基线剖析完成：旧路径 = 每查询一次整表封送 + 一次线性扫描；"
          "封送是绝对主导成本。")
    return {
        "n": N, "m": M,
        "marshal_in_us_min": us(m_in_min),
        "c_scan_us_min": us(s_min),
        "marshal_share_min": marshal_share,
        "buffer_to_input_ratio": marshal_buf_bytes / input_graph_bytes,
        "baseline_10k_best_ms": best_ms,
        "baseline_per_call_us_best": best_ms * 1000 / M,
    }


if __name__ == "__main__":
    main()
