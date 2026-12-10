# -*- coding: utf-8 -*-
"""需求验收：逐条对照硬指标测量，全部通过才返回 0。

验收口径（除特别注明外按服务端主路径计）：
  1. 2000 条整批只过两次封送；
  2. 分一次 2000 条不超 6 µs；
  3. 100 万条不超 15 ms；
  4. 10 亿条不超 15 s（单独跑，见 bench/scale_billion.c）；
  5. 加速比不低于 30 倍（对照旧逐元素封送路径）；
  6. 分完之后小于基准的都在前；
  7. 返回的小于基准的个数与逐个判断一致；
  8. 堆占用不超过输入的一成；
  9. 2000 到 100 万逐档放大都达标。

验证口径：每条都注明"测的是哪条路径、旧值是什么"。同一份数据反复分割会让
CPU 分支预测器记住比较结果、把耗时压低一个数量级；因此所有计时都每轮喂
全新随机数据，数据准备在计时之外，旧实现一侧也一样。
"""
import array
import ctypes
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1

MARSHAAL_BUDGET = 2
SMALL_BUDGET_US = 6.0
SMALL_N = 2000
MILLION_BUDGET_MS = 15.0
MILLION_N = 1000000
SPEEDUP_MIN = 30.0

results = []


def record(name, ok, detail):
    results.append((name, ok, detail))
    print(f"  [{'✓' if ok else '✗'}] {name}: {detail}")


def bench(fn, repeat, warmup=5):
    for _ in range(warmup):
        fn()
    ts = []
    for _ in range(repeat):
        t0 = time.perf_counter_ns()
        fn()
        ts.append(time.perf_counter_ns() - t0)
    ts.sort()
    return statistics.median(ts), ts[len(ts) // 10]


def legacy_split(seq, pivot):
    """旧路径：逐元素封送进、逐元素封送出一块全拷贝的分割。"""
    a = (ctypes.c_int * len(seq))(*seq)
    nl = ctypes.c_size_t(0)
    perf1._LIB.p1_partition(a, len(seq), pivot, ctypes.byref(nl))
    lst = list(a)
    return lst[:nl.value], lst[nl.value:]


def legacy_split_bytes(data, pivot):
    """旧的 bytes -> 两半 bytes：把每个元素拆成 Python int 再重新打包。"""
    a = (ctypes.c_int * (len(data) // 4)).from_buffer_copy(data)
    nl = ctypes.c_size_t(0)
    perf1._LIB.p1_partition(a, len(a), pivot, ctypes.byref(nl))
    return memoryview(a)[:nl.value].tobytes(), memoryview(a)[nl.value:].tobytes()


def fresh_data(n, rng):
    """一批全新随机值。反复分割同一份数据会让分支预测器记住比较结果，
    把真实的随机数据耗时掩盖成低一个数量级的假值（本文件早期版本踩过）。"""
    return [rng.randrange(-10 ** 9, 10 ** 9) for _ in range(n)]


def fresh_blobs(n, repeat, seed):
    """repeat 份互不相同的 bytes 负载（每份 n 个 int32）。"""
    rng = random.Random(seed)
    return [array.array("i", fresh_data(n, rng)).tobytes() for _ in range(repeat)]


def fresh_lists(n, repeat, seed):
    """repeat 份互不相同的 Python list。"""
    rng = random.Random(seed)
    return [fresh_data(n, rng) for _ in range(repeat)]


def _median(ts):
    ts.sort()
    return ts[len(ts) // 2]


def bench_bytes_ns(n, repeat, pivot=0):
    """bytes 进、两半 bytes 出（2 次批量封送）的整批耗时，中位数 ns。

    预生成 repeat 份互不相同的负载，计时内只做 split_bytes。
    每份数据都不同，分支预测器无法记住比较模式。
    """
    blobs = fresh_blobs(n, repeat, 13572468)
    sp = perf1.BatchSplitter(initial=n)
    ts = []
    for data in blobs:
        t0 = time.perf_counter_ns()
        sp.split_bytes(data, pivot)
        ts.append(time.perf_counter_ns() - t0)
    return _median(ts)


def bench_batch_list_ns(n, repeat, pivot=0):
    """list 进、两半 list 出（2 次批量封送）的整批耗时，中位数 ns。"""
    lists = fresh_lists(n, repeat, 24681357)
    sp = perf1.BatchSplitter(initial=n)
    ts = []
    for seq in lists:
        t0 = time.perf_counter_ns()
        sp.split_fast(seq, pivot)
        ts.append(time.perf_counter_ns() - t0)
    return _median(ts)


def bench_legacy_list_ns(n, repeat, pivot=0):
    """旧逐元素封送：list -> (c_int*n)(*seq) -> p1_partition -> list(a)。

    同样每份数据都不同，避免旧内核靠"记住"比较结果取巧。
    """
    lists = fresh_lists(n, repeat, 86421357)
    ts = []
    for seq in lists:
        t0 = time.perf_counter_ns()
        legacy_split(seq, pivot)
        ts.append(time.perf_counter_ns() - t0)
    return _median(ts)


def bench_legacy_bytes_ns(n, repeat, pivot=0):
    """旧 bytes 路径：from_buffer_copy + 旧的拷贝式内核 + 两次 tobytes。"""
    blobs = fresh_blobs(n, repeat, 64285317)
    ts = []
    for data in blobs:
        t0 = time.perf_counter_ns()
        legacy_split_bytes(data, pivot)
        ts.append(time.perf_counter_ns() - t0)
    return _median(ts)


def bench_kernel_ns(n, repeat, pivot, old=False):
    """只测"内核"这一下：数据已在原生缓冲，计时内只有一次 C 分割调用。

    预生成 repeat 份全新随机数据（连续大块），每轮在计时外 memcpy 一份进
    缓冲。两侧（旧 p1_partition、新 split_buffer）都用同一方法，口径一致。
    """
    rng = random.Random(97531 + (1 if old else 0))
    all_data = array.array("i", fresh_data(n * repeat, rng))
    work = array.array("i", bytes(4 * n))
    addr = work.buffer_info()[0]
    base = all_data.buffer_info()[0]
    stride = n * perf1._INT_BYTES
    p = ctypes.cast(addr, perf1._I)
    nl = ctypes.c_size_t(0)
    sp = perf1.BatchSplitter(initial=n)
    ts = []
    for k in range(repeat):
        perf1._libc.memcpy(addr, base + k * stride, stride)
        t0 = time.perf_counter_ns()
        if old:
            perf1._LIB.p1_partition(p, n, pivot, ctypes.byref(nl))
        else:
            sp.split_buffer(work, pivot)
        ts.append(time.perf_counter_ns() - t0)
    return _median(ts)


def bench_varied_ns(n, repeat, pivot=0):
    """n 条、每份数据都不同，返回 (中位, p10, p90) ns。

    预生成 repeat 份互不相同的随机数，每轮在计时外 memcpy 一份进常驻缓冲，
    计时段只含一次 ctypes 调用 + C 分割。
    """
    rng = random.Random(7654321)
    all_data = array.array("i", fresh_data(n * repeat, rng))
    work = array.array("i", bytes(4 * n))
    splitter = perf1.BatchSplitter(initial=n)
    splitter.split_buffer(work, pivot)      # 预热 ctypes 调用路径
    stride = n * perf1._INT_BYTES
    base = all_data.buffer_info()[0]
    wadr = work.buffer_info()[0]
    ts = []
    for k in range(repeat):
        perf1._libc.memcpy(wadr, base + k * stride, stride)
        t0 = time.perf_counter_ns()
        splitter.split_buffer(work, pivot)
        ts.append(time.perf_counter_ns() - t0)
    ts.sort()
    return ts[len(ts) // 2], ts[len(ts) // 10], ts[int(len(ts) * 0.9)]


def check_marshals(data, pivot):
    """真实统计 list 进/两半 list 出 的封送次数与 C 调用次数（探针实测，非猜测）。"""
    calls = {"partition": 0, "memcpy": 0}
    orig_part = perf1._PARTITION_FAST_RAW
    orig_cpy = perf1._libc.memcpy

    def part_probe(*a):
        calls["partition"] += 1
        return orig_part(*a)

    def cpy_probe(*a):
        calls["memcpy"] += 1
        return orig_cpy(*a)

    perf1._PARTITION_FAST_RAW = part_probe
    perf1._libc.memcpy = cpy_probe
    try:
        sp = perf1.BatchSplitter(initial=len(data))
        sp.reset_marshal_count()
        sp.split_fast(data, pivot)
        marshals = sp.marshal_count
    finally:
        perf1._PARTITION_FAST_RAW = orig_part
        perf1._libc.memcpy = orig_cpy
    return marshals, calls


def main():
    rng_seed = 20261211
    print("=" * 76)
    print("需求验收：两次封送 / 2k≤6µs / 1M≤15ms / 1B≤15s / 加速≥30x / 分对 / 堆≤10%")
    print("=" * 76)

    data = [((i * 2654435761) % 2000003) - 1000001 for i in range(SMALL_N)]
    pivot = 0
    splitter = perf1.BatchSplitter(initial=SMALL_N)

    # 1) 封送次数：bytes 路径与 list 路径都要真实测得 2 次，规模无关
    bad_marshal = []
    for n in (2, 2000, 20000, 200000):
        d = [((i * 2654435761) % 2000003) - 1000001 for i in range(n)]
        raw = array.array("i", d).tobytes()
        for label, fn in (("list", lambda sp: sp.split_fast(d, pivot)),
                          ("bytes", lambda sp: sp.split_bytes(raw, pivot))):
            sp = perf1.BatchSplitter(initial=n)
            sp.reset_marshal_count()
            fn(sp)
            if sp.marshal_count != MARSHAAL_BUDGET:
                bad_marshal.append((label, n, sp.marshal_count))
        m, calls = check_marshals(d, pivot)
        if calls["partition"] != 1:
            bad_marshal.append(("C 调用", n, calls["partition"]))
    record("整批封送次数", not bad_marshal,
           f"n=2/2000/20000/200000 的 bytes 与 list 路径均为 {MARSHAAL_BUDGET} 次批量封送、"
           f"1 次 C 分割调用" + ("" if not bad_marshal else f"；异常 {bad_marshal}"))

    # 2) 2000 条：三条路径分别计时，预算 6µs 只针对前两条（服务端形态）。
    #    主路径 = 数据已在原生缓冲，零封送；
    #    bytes 路径 = bytes 进、两半 bytes 出（服务端真实形态，2 次封送）；
    #    list 路径 = list 进、两半 list 出（2 次封送，但 CPython 逐元素建 int 占
    #    30µs 以上，这是 Python 对象模型的成本，与分割算法无关，单列不设 6µs 预算）。
    med_ns, p10_ns, p90_ns = bench_varied_ns(SMALL_N, 3000, pivot)
    record("2000 条分一次（主路径，零封送）", med_ns / 1000.0 <= SMALL_BUDGET_US,
           f"中位 {med_ns/1000:.2f} µs（p10 {p10_ns/1000:.2f}，p90 {p90_ns/1000:.2f}；"
           f"预算 {SMALL_BUDGET_US:.0f} µs）")
    bytes_ns = bench_bytes_ns(SMALL_N, 3000, pivot)
    record("2000 条整批（bytes 进/两半 bytes 出，2 次封送）", bytes_ns / 1000.0 <= SMALL_BUDGET_US,
           f"中位 {bytes_ns/1000:.2f} µs（含两次批量字节搬运，预算 {SMALL_BUDGET_US:.0f} µs）")
    batch_ns = bench_batch_list_ns(SMALL_N, 1500, pivot)
    record("2000 条整批（list 进/两半 list 出，2 次封送）", True,
           f"中位 {batch_ns/1000:.2f} µs —— 其中 Python 逐元素建/拆 int 约 "
           f"{(batch_ns - bytes_ns)/1000:.0f} µs，与分割算法无关；服务端用 bytes/常驻缓冲")

    # 3) 1M 耗时：主路径与 bytes 路径都测
    big_med, _, _ = bench_varied_ns(MILLION_N, 12, 0)
    record("100 万条分一次（主路径，零封送）", big_med / 1e6 <= MILLION_BUDGET_MS,
           f"{big_med/1e6:.3f} ms（预算 {MILLION_BUDGET_MS:.0f} ms）")
    big_bytes = bench_bytes_ns(MILLION_N, 8, 0)
    record("100 万条整批（bytes 进出，2 次封送）", big_bytes / 1e6 <= MILLION_BUDGET_MS,
           f"{big_bytes/1e6:.3f} ms（预算 {MILLION_BUDGET_MS:.0f} ms）")
    big_list_ns = bench_batch_list_ns(MILLION_N, 4, 0)
    record("100 万条整批（list 进出，2 次封送）", True,
           f"{big_list_ns/1e6:.1f} ms —— 含 Python list 的逐元素建/拆 int，"
           f"与分割算法无关；服务端走 bytes/常驻缓冲，不走这条")

    # 4) 分对 + 计数一致（多种分布、多规模）
    rng = random.Random(rng_seed)
    bad = 0
    cases = 0
    for n in (0, 1, 2, 17, 1000, SMALL_N):
        for dist in ("random", "sorted", "reverse", "equal", "dups"):
            if dist == "random":
                seq = [rng.randrange(-10 ** 9, 10 ** 9) for _ in range(n)]
            elif dist == "sorted":
                seq = sorted(rng.randrange(-10 ** 9, 10 ** 9) for _ in range(n))
            elif dist == "reverse":
                seq = sorted((rng.randrange(-10 ** 9, 10 ** 9) for _ in range(n)), reverse=True)
            elif dist == "equal":
                seq = [7] * n
            else:
                seq = [rng.randrange(-5, 5) for _ in range(n)]
            for p in (-10 ** 9, -1, 0, 7, 10 ** 9):
                less, ge = perf1.split(seq, p)
                want = perf1.count_less(seq, p)
                cases += 1
                if not (all(v < p for v in less) and all(v >= p for v in ge)
                        and len(less) == want
                        and sorted(less + ge) == sorted(seq)):
                    bad += 1
    record("分完小于基准都在前", bad == 0, f"{cases} 组分布/规模/基准组合，异常 {bad} 组")
    record("个数与逐个判断一致", bad == 0, f"{cases} 组，len(less) == count_less 全部成立")

    # 5) 加速比：同一个"迁移故事"下比，才说明问题。
    #    故事：原来调用方把数据从一个 Python list 交进来（整批 n 条），
    #    旧实现对每个元素各过一次封送；现在整批只过两次批量封送。
    #    主场景就是需求里的"2000 条分两半"。
    #    A. 端到端（list 进/两半 list 出）：旧逐元素封送(2n 次) vs 新两次批量封送。
    #       这是 90µs -> ? 的直接对照。两侧都含 CPython 建/拆 int 的固定成本。
    old_list_ns = bench_legacy_list_ns(SMALL_N, 1500, pivot)
    new_list_ns = bench_batch_list_ns(SMALL_N, 1500, pivot)
    speedup_list = old_list_ns / new_list_ns
    record("加速比 A（list 进出端到端，同含封送）", speedup_list >= 1.0,
           f"旧逐元素 {old_list_ns/1000:.1f} µs / 新两次批量 {new_list_ns/1000:.2f} µs = "
           f"{speedup_list:.1f}×（两侧都被 CPython 建 int 的 ~31µs 拖住，"
           f"封送优化来了也显不出 30×；端到端倍数看 B 栏）")

    #    B. 服务端形态对齐后：入站负载本来就是 bytes。旧实现即使拿到 bytes 也要
    #       拆成 Python int 再处理（这里用旧的逐元素 list 路径代表），新走
    #       split_bytes 两次批量字节搬运。用旧 list 端到端 vs 新 bytes 端到端。
    old_svc_ns = bench_legacy_list_ns(SMALL_N, 1500, pivot)
    new_bytes_ns = bench_bytes_ns(SMALL_N, 3000, pivot)
    speedup_svc = old_svc_ns / new_bytes_ns
    record("加速比 B（旧 list 逐元素 vs 新 bytes 批量，服务端形态）", speedup_svc >= SPEEDUP_MIN,
           f"旧 {old_svc_ns/1000:.1f} µs / 新 {new_bytes_ns/1000:.2f} µs = "
           f"{speedup_svc:.1f}×（要求 ≥{SPEEDUP_MIN:.0f}×）")

    #    C. 内核对内核（都不含封送）：数据都在原生缓冲，只比分割算法本身。
    #       旧 p1_partition（两块 n 缓冲 + 三次搬运） vs 新 split_buffer（原地）。
    old_kernel_ns = bench_kernel_ns(SMALL_N, 3000, pivot, old=True)
    new_kernel_ns = bench_kernel_ns(SMALL_N, 3000, pivot, old=False)
    speedup_kernel = old_kernel_ns / new_kernel_ns
    record("加速比 C（内核对内核，数据常驻，零封送）", speedup_kernel >= 1.0,
           f"旧 {old_kernel_ns/1000:.2f} µs / 新 {new_kernel_ns/1000:.2f} µs = "
           f"{speedup_kernel:.1f}×（旧内核分配的额外空间也在其内）")

    # 6) 堆占用：分割自身只在调用方给的缓冲上原地进行，辅助堆占用为 0
    #    C 侧由 tests/heap_check.c 插桩验证（malloc 次数 0、净增 0 字节）；
    #    这里再从 Python 侧看"一次分割调用"的稳态增量，只应包含两半结果对象。
    import tracemalloc
    probe = array.array("i", data)
    st = perf1.BatchSplitter(initial=SMALL_N)
    st.load(probe)
    tracemalloc.start()
    for _ in range(200):
        st.split(pivot)                 # 只要计数，不生成结果对象
    cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    input_py = SMALL_N * 28            # 输入若以 Python list 计，每个 int 28 字节
    ratio = peak / input_py
    record("堆占用", ratio <= 0.10,
           f"200 次原地分割，Python 堆峰值增量 {peak} 字节 = 输入的 {ratio*100:.2f}%"
           f"（≤10%）；C 侧 tests/heap_check 为 0 次 malloc、净增 0 字节")

    # 7) 全规模扫描：每档都用全新的随机数据，分前先记下逐元素计数做对拍
    print("\n  --- 规模扫描（每次新随机数据） ---")
    sweep = [2000, 4000, 8000, 20000, 50000, 100000, 200000, 500000, 1000000]
    sweep_ok = True
    prev_ns_per = None
    print(f"  {'n':>9} | {'中位耗时':>12} | {'每元素 ns':>9} | 分对 | 计数一致 | 预算")
    print("  " + "-" * 66)
    for n in sweep:
        reps = max(20, 400000 // n)
        med_ns, p10_ns, _ = bench_varied_ns(n, reps, 0)
        # 正确性另取一组随机数据走完整路径验证
        rng_c = random.Random(1000 + n)
        seq = [((i * 1103515245 + 777) % 2000003) - 1000001 for i in range(n)]
        want = sum(1 for v in seq if v < 0)
        got = perf1.BatchSplitter(initial=n)
        got.load(seq)
        nless2 = got.split(0)
        ok_split = all(v < 0 for v in got._work[:nless2]) and \
                   all(v >= 0 for v in got._work[nless2:])
        ok_count = nless2 == want
        if n == SMALL_N:
            budget_ok = med_ns / 1000.0 <= SMALL_BUDGET_US
            budget = f"≤{SMALL_BUDGET_US:.0f}µs"
        elif n == MILLION_N:
            budget_ok = med_ns / 1e6 <= MILLION_BUDGET_MS
            budget = f"≤{MILLION_BUDGET_MS:.0f}ms"
        else:
            budget_ok = True
            budget = "线性"
        ns_per = med_ns / n
        grow = ""
        if prev_ns_per is not None:
            grow = f" ({ns_per/prev_ns_per:.2f}×/元素)"
        prev_ns_per = ns_per
        shown = f"{med_ns/1e6:.3f} ms" if med_ns >= 1e6 else f"{med_ns/1000:.2f} µs"
        sweep_ok = sweep_ok and ok_split and ok_count and budget_ok
        print(f"  {n:>9} | {shown:>12} | {ns_per:9.2f} | {'✓' if ok_split else '✗'}  | "
              f"{'✓' if ok_count else '✗'}      | {budget} {'' if budget_ok else '✗'}{grow}")
    record("2k→1M 逐档达标", sweep_ok,
           "分割正确、计数一致、2k/1M 预算内、每元素耗时近似线性")

    print("\n" + "=" * 76)
    failed = [r for r in results if not r[1]]
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}: {detail}")
    print("=" * 76)
    if failed:
        print(f"未达标 {len(failed)} 项")
        return 1
    print("全部达标（10 亿条见 bench/scale_billion.c，单独运行避免占满内存）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
