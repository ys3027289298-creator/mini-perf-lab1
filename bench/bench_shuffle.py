# -*- coding: utf-8 -*-
"""洗牌需求验收基准：逐条测量 prompt 里的硬指标。

测量口径：每点先预热，再重复若干次，用 perf_counter_ns 取样本，
报告 min（单次最好情况，对应“打乱一次”的 SLA）与 median（稳态典型值）。

路径分三类，避免把封送成本算到洗牌核心头上：
  A0  C 核心直连：常驻原生缓冲 + ctypes 直接调 p1_shuffle_fast（10us/10ms 预算口径）；
  A1  零拷贝包装：BatchShuffler.shuffle_buffer(array)，服务端主路径；
  A2  含缓冲复位：每次先 array->array 批量装载再洗牌（模拟入站落地）；
  B   list->list：shuffle_fast 整批两次批量封送（只报告，不套 10us 预算）；
  C   对照：旧 p1_shuffle 朴素基线、系统 random.Random.shuffle。

用法：python3 -I bench/bench_shuffle.py [--check]
      --check 时硬指标不过则退出码 1（供 make bench / CI 使用）。
"""
import array
import ctypes
import os
import random
import statistics
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))
import perf1  # noqa: E402

SEED = 20261211
BUDGET_2K_US = 10.0
BUDGET_1M_MS = 10.0


def samples_ns(fn, repeat, warmup=5):
    for _ in range(warmup):
        fn()
    ts = []
    for _ in range(repeat):
        t0 = time.perf_counter_ns()
        fn()
        ts.append(time.perf_counter_ns() - t0)
    ts.sort()
    return ts


def report(label, ts_ns, budget=None, budget_unit="us", check=None):
    """打印一行；check(med, mn) -> bool 时返回是否达标。"""
    med = statistics.median(ts_ns) / 1000.0
    mn = ts_ns[0] / 1000.0
    if budget_unit == "ms":
        med_disp, mn_disp, bud = med / 1000.0, mn / 1000.0, budget
        unit = "ms"
    else:
        med_disp, mn_disp, bud, unit = med, mn, budget, "us"
    ok = None
    flag = ""
    if check is not None:
        ok = bool(check(med_disp, mn_disp))
        flag = "  ✓达标" if ok else "  ✗超预算"
    print(f"  {label:42s} med={med_disp:10.3f} {unit}  min={mn_disp:10.3f} {unit}"
          + (f"  预算 {bud:g} {unit}{flag}" if budget is not None else ""))
    return ok, med_disp, mn_disp


def permutation_ok_int_array(arr, n):
    return sorted(arr) == list(range(n))


def main(check=False):
    failures = []
    print("=" * 92)
    print("洗牌验收：同种子可复现 / 异种子不同 / 排列唯一 / n=1 不变 / "
          "2000 条 ≤10us / 100 万条 ≤10ms / 整批两次封送（封送见 tests/marshal_check.py）")
    print("=" * 92)

    # ---------------- n = 2000 ----------------
    n = 2000
    data = [(i * 37) % 1000 for i in range(n)]
    print(f"\n--- n={n}（预算 {BUDGET_2K_US:g} us，种子 {SEED}）---")

    bigbuf = array.array("i", list(range(n)))
    carr = (ctypes.c_int * n).from_buffer(bigbuf)
    fast = perf1._LIB.p1_shuffle_fast
    ts = samples_ns(lambda: fast(carr, n, SEED), repeat=500, warmup=20)
    ok, med, mn = report("A0 C 核心直连 p1_shuffle_fast", ts,
                         budget=BUDGET_2K_US,
                         check=lambda m, b: m <= BUDGET_2K_US and b <= BUDGET_2K_US)
    if ok is False:
        failures.append("n=2000 C 核心超 10us")
    # 正确性：全新缓冲单次洗牌
    chk = array.array("i", list(range(n)))
    fast((ctypes.c_int * n).from_buffer(chk), n, SEED)
    assert permutation_ok_int_array(chk, n), "n=2000 核心结果非排列"
    print("    正确性：identity 洗牌后 0..1999 各出现一次 ✓")

    sh = perf1.BatchShuffler(initial=n)
    buf = array.array("i", data)
    src = array.array("i", data)
    ts = samples_ns(lambda: sh.shuffle_buffer(buf, SEED), repeat=500, warmup=20)
    ok1, _, _ = report("A1 shuffle_buffer（零拷贝包装）", ts,
                       budget=BUDGET_2K_US,
                       check=lambda m, b: b <= BUDGET_2K_US)
    if ok1 is False:
        failures.append("n=2000 shuffle_buffer 最小值超 10us")

    ts = samples_ns(lambda: (buf.__setitem__(slice(None), src),
                            sh.shuffle_buffer(buf, SEED)), repeat=300, warmup=10)
    report("A2 含 array 批量复位 + 洗牌", ts)

    shf = perf1.BatchShuffler(initial=n)
    ts = samples_ns(lambda: shf.shuffle_fast(data, SEED), repeat=200, warmup=10)
    report("B shuffle_fast（list 进 list 出，两次封送）", ts)

    # 封送分段
    shm = perf1.BatchShuffler(initial=n)
    ts_in = samples_ns(lambda: shm.load(data), repeat=300, warmup=10)
    shm.load(data)
    ts_out = samples_ns(lambda: shm.to_list(), repeat=300, warmup=10)
    print(f"  {'  其中 load 批量封送(进)':42s} med={statistics.median(ts_in)/1000:9.2f} us"
          f"  min={ts_in[0]/1000:9.2f} us")
    print(f"  {'  其中 to_list 批量封送(出)':42s} med={statistics.median(ts_out)/1000:9.2f} us"
          f"  min={ts_out[0]/1000:9.2f} us")

    # 对照：旧朴素 C 基线 + 系统 Python 洗牌
    old_arr = (ctypes.c_int * n)(*data)
    old = perf1._LIB.p1_shuffle
    ts = samples_ns(lambda: old(old_arr, n, 7), repeat=300, warmup=10)
    report("C 旧 p1_shuffle 朴素基线（每位置全量取步）", ts)

    rng = random.Random(SEED)
    tmp = data[:]
    ts = samples_ns(lambda: (tmp.__setitem__(slice(None), data), rng.shuffle(tmp)),
                    repeat=200, warmup=5)
    report("C 系统 random.Random(seed).shuffle", ts)

    # 确定性双跑（经公开 Python 接口）
    r1 = perf1.shuffle(data, SEED)
    r2 = perf1.shuffle(data, SEED)
    r3 = perf1.shuffle(data, SEED)
    assert r1 == r2 == r3, "同种子结果不一致"
    seeds_diff = len({tuple(perf1.shuffle(list(range(64)), s)) for s in range(64)})
    assert seeds_diff == 64, "种子区分失败"
    print(f"    确定性：同种子 3 次完全一致 ✓；n=64 种子 0..63 产出 {seeds_diff} 种排列 ✓")

    # ---------------- n = 1_000_000 ----------------
    n3 = 1_000_000
    print(f"\n--- n={n3}（预算 {BUDGET_1M_MS:g} ms）---")
    big_ident = array.array("i", range(n3))
    big_carr = (ctypes.c_int * n3).from_buffer(big_ident)
    ts = samples_ns(lambda: fast(big_carr, n3, SEED), repeat=15, warmup=2)
    ok, med_ms, mn_ms = report("A0 C 核心直连 p1_shuffle_fast", ts,
                               budget=BUDGET_1M_MS, budget_unit="ms",
                               check=lambda m, b: m <= BUDGET_1M_MS and b <= BUDGET_1M_MS)
    if ok is False:
        failures.append("n=1M C 核心超 10ms")

    chk3 = array.array("i", range(n3))
    fast((ctypes.c_int * n3).from_buffer(chk3), n3, SEED)
    assert sorted(chk3) == list(range(n3)), "n=1M 核心结果非排列"
    print("    正确性：100 万条洗牌后每个元素出现且仅出现一次 ✓")

    sh3 = perf1.BatchShuffler(initial=n3)
    big_data = array.array("i", [(i * 37) % 1000 for i in range(n3)])
    ts = samples_ns(lambda: sh3.shuffle_buffer(big_data, SEED), repeat=15, warmup=2)
    ok1, med_ms1, _ = report("A1 shuffle_buffer（零拷贝包装）", ts,
                              budget=BUDGET_1M_MS, budget_unit="ms",
                              check=lambda m, b: b <= BUDGET_1M_MS)
    if ok1 is False:
        failures.append("n=1M shuffle_buffer 最小值超 10ms")

    # 全 list 路径只跑 3 次看量级（含两次封送）
    big_list = [(i * 37) % 1000 for i in range(n3)]
    ts = samples_ns(lambda: perf1.shuffle(big_list, SEED), repeat=3, warmup=0)
    report("B shuffle（list->list 两次封送，参考）", ts, budget_unit="ms")
    assert sorted(perf1.shuffle(big_list, SEED)) == sorted(big_list)

    # ---------------- 结论 ----------------
    print("\n" + "=" * 92)
    if failures:
        print("验收结论：存在未达标项 ✗  " + "; ".join(failures))
        if check:
            return 1
    else:
        print("验收结论：全部硬指标达标 ✓"
              f"（n=2000 C 核心 med={med:.2f} us；n=1M med={med_ms:.3f} ms）")
        print("另见：tests/test_shuffle.py（正确性/金向量/跨进程）、"
              "tests/marshal_check.py（两次封送计数）、bench/scale_sweep.py（逐档扫描）、"
              "tests/test_shuffle_server.py（种子落库 + 接口 + 分片核对）")
        if check:
            return 0
    return 0


if __name__ == "__main__":
    sys.exit(main(check="--check" in sys.argv))
