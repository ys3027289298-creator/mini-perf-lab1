# -*- coding: utf-8 -*-
"""洗牌需求的 Python 验收测试。

直接运行：``python3 -I tests/test_shuffle.py``（Makefile ``make test`` 即此）；
也兼容 pytest：``pytest tests/test_shuffle.py``。

覆盖需求逐条：
  * 同一种子两次结果相同（含 BatchShuffler 三条路径、跨进程）；
  * 不同种子结果不同；
  * 洗牌后每个元素出现且仅出现一次（多分布、多规模到 1M）；
  * 条数为 1 结果不变；n=0 不崩；
  * 两千条整批只走批量接口（封送次数在 marshal_check.py 里计数验证）；
  * 打乱一次 <= 10us（n=2000，ctypes 直连 C 核心口径）；
  * 一百万条 <= 10ms；
  * 与 python/shuffle_spec.py 的规范算法、tests/shuffle_golden.json 金向量逐元素一致
    （金向量是跨机器复现的锚点）。
"""
import ctypes
import json
import os
import subprocess
import sys
import time
from collections import Counter

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))

import perf1          # noqa: E402
import shuffle_spec   # noqa: E402

GOLDEN_PATH = os.path.join(_HERE, "shuffle_golden.json")
CROSSCHECK_DRIVER = os.path.join(_HERE, "golden_crosscheck.py")

BUDGET_2K_US = 10.0
BUDGET_1M_MS = 10.0


def _load_golden():
    with open(GOLDEN_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _c_call_timing(n, seed, repeat):
    """在常驻 ctypes 缓冲上直接计时 C 核心（不含 Python 列表封送）。"""
    arr = (ctypes.c_int * n)(*range(n))
    fn = perf1._LIB.p1_shuffle_fast
    fn(arr, n, seed)  # 预热（首次 FFI/缓存）
    samples = []
    for _ in range(repeat):
        t0 = time.perf_counter_ns()
        fn(arr, n, seed)
        samples.append(time.perf_counter_ns() - t0)
    samples.sort()
    return samples[0] / 1000.0, samples[len(samples) // 2] / 1000.0  # us


# ---------------------------------------------------------------------------

def test_golden_file_matches_spec_and_c_binding():
    golden = _load_golden()
    assert golden == shuffle_spec.golden_vectors(), "提交的金向量与规范实现不同步"
    for name, n, seed in shuffle_spec.GOLDEN_CASES:
        expected = golden[name]
        spec_out = shuffle_spec.canonical_permutation(n, seed)
        assert spec_out == expected, f"{name}: 规范实现与金向量不一致"
        c_out = perf1.shuffle(list(range(n)), seed)
        assert c_out == expected, f"{name}: C/ctypes 输出与金向量不一致"
    print(f"  ok: 金向量 {len(golden)} 组（含 n=2000）与规范实现、C 绑定三方一致")


def test_same_seed_reproducible():
    data = [(i * 37) % 1000 for i in range(2000)]
    seed = 20261210
    first = perf1.shuffle(data, seed)
    for _ in range(9):
        assert perf1.shuffle(data, seed) == first, "模块级 shuffle 同种子结果漂移"
    # 输入不被修改
    assert data == [(i * 37) % 1000 for i in range(2000)], "shuffle 修改了输入 list"

    s = perf1.BatchShuffler(initial=2000)
    r1 = s.shuffle_fast(data, seed)
    r2 = s.shuffle_fast(data, seed)
    assert r1 == r2 == first, "BatchShuffler 便捷路径同种子不一致"

    s.load(data)
    s.shuffle(seed)
    r3 = s.to_list()
    assert r3 == first, "load+shuffle+to_list 路径不一致"

    import array
    buf = array.array("i", data)
    ret = s.shuffle_buffer(buf, seed)
    assert ret is buf and list(buf) == first, "shuffle_buffer 零拷贝路径不一致"
    print("  ok: 同一种子连跑 10 次 + 三条绑定路径结果逐元素相同，输入不变")


def test_cross_process_same_vector():
    """全新解释器进程加载同一个 .so，输出必须与本进程/金向量一致。"""
    n, seed = 2000, 20261210
    cmd = [sys.executable, "-I", CROSSCHECK_DRIVER, str(n), str(seed)]
    out1 = subprocess.run(cmd, check=True, capture_output=True, text=True).stdout
    out2 = subprocess.run(cmd, check=True, capture_output=True, text=True).stdout
    v1 = [int(x) for x in out1.split()]
    v2 = [int(x) for x in out2.split()]
    golden = _load_golden()["n2000_seed20261210"]
    assert v1 == v2 == golden, "跨进程洗牌结果不一致或偏离金向量"
    print("  ok: 两个独立进程经 ctypes 调同一 .so，n=2000 seed=20261210 与金向量一致")


def test_different_seeds_differ():
    n = 2000
    seeds = [0, 1, 2, 3, 7, 42, 20261210, 0x123456789ABCDEF0,
             0xDEADBEEFCAFEBABE, 0xFFFFFFFFFFFFFFFF]
    outs = [tuple(perf1.shuffle(list(range(n)), sd)) for sd in seeds]
    assert len(set(outs)) == len(seeds), "存在不同种子产出相同排列"
    # 小规模上更密的种子扫描
    small = {tuple(perf1.shuffle(list(range(64)), sd)) for sd in range(64)}
    assert len(small) == 64, "n=64 时 seed 0..63 未两两区分"
    print("  ok: 10 个代表性种子（含 64 位）n=2000 两两不同；n=64 种子 0..63 全区分")


def test_permutation_every_element_once():
    rng_seed = 20261211
    import random
    rng = random.Random(rng_seed)
    distributions = {
        "identity": lambda n: list(range(n)),
        "reverse": lambda n: list(range(n, 0, -1)),
        "narrow_dup": lambda n: [rng.randrange(-3, 4) for _ in range(n)],
        "wide_signed": lambda n: [rng.randint(-2 ** 31, 2 ** 31 - 1) for _ in range(n)],
        "all_equal": lambda n: [7] * n,
        "pattern": lambda n: [((i * 37) % 100) - 50 for i in range(n)],
    }
    sizes = [0, 1, 2, 3, 23, 24, 25, 64, 100, 2000, 20000]
    for dname, gen in distributions.items():
        for n in sizes:
            data = gen(n)
            got = perf1.shuffle(data, rng.randrange(1 << 63))
            assert len(got) == n, f"{dname} n={n} 长度变化"
            assert Counter(got) == Counter(data), f"{dname} n={n} 多重集合改变"
            assert sorted(got) == sorted(data), f"{dname} n={n} 排序对拍失败"
    # 逐档放大到 1M：每档都必须是合法排列
    for n in [1000, 2000, 5000, 10000, 50000, 100000, 500000, 1_000_000]:
        got = perf1.shuffle(list(range(n)), 7)
        assert got == shuffle_spec.canonical_permutation(n, 7)
        assert len(set(got)) == n, f"n={n} 出现重复/丢失元素"
    print("  ok: 6 种分布 × 11 个规模（含 0/1）多重集合不变；1k→1M 八档全部为合法排列")


def test_n1_unchanged():
    for value in (0, 1, -1, 42, -123456789, 2 ** 31 - 1, -(2 ** 31)):
        for seed in (0, 1, 7, 0xFFFFFFFFFFFFFFFF):
            assert perf1.shuffle([value], seed) == [value], (value, seed)
    import array
    buf = array.array("i", [123456])
    perf1.BatchShuffler().shuffle_buffer(buf, 999)
    assert list(buf) == [123456]
    assert perf1.shuffle([] , 1) == []
    print("  ok: n=1 对任意 int 值与任意种子结果不变；n=0 返回空且不崩")


def test_perf_budget_2k_10us():
    best_us, med_us = _c_call_timing(2000, 7, repeat=300)
    print(f"  n=2000 ctypes 直连 C 核心: best={best_us:.3f} us med={med_us:.3f} us "
          f"（预算 {BUDGET_2K_US:.0f} us）")
    assert med_us <= BUDGET_2K_US, f"n=2000 中位数 {med_us:.2f}us 超过 10us"
    assert best_us <= BUDGET_2K_US, f"n=2000 最小值 {best_us:.2f}us 超过 10us"


def test_perf_budget_1m_10ms():
    best_us, med_us = _c_call_timing(1_000_000, 7, repeat=20)
    best_ms, med_ms = best_us / 1000.0, med_us / 1000.0
    print(f"  n=1000000 ctypes 直连 C 核心: best={best_ms:.3f} ms med={med_ms:.3f} ms "
          f"（预算 {BUDGET_1M_MS:.0f} ms）")
    assert med_ms <= BUDGET_1M_MS, f"n=1M 中位数 {med_ms:.2f}ms 超过 10ms"
    assert best_ms <= BUDGET_1M_MS, f"n=1M 最小值 {best_ms:.2f}ms 超过 10ms"


def test_buffer_reuse_stable_capacity():
    import array
    s = perf1.BatchShuffler(initial=2000)
    cap0 = s.capacity
    assert cap0 >= 2000
    data = [(i * 31) % 999 for i in range(2000)]
    for _ in range(100):
        out = s.shuffle_fast(data, 123)
        assert Counter(out) == Counter(data)
    assert s.capacity == cap0, "同规模 100 批后缓冲容量增长"
    s.shuffle_fast([1, 2, 3], 1)
    assert s.capacity == cap0, "更小批次导致缩容/重分配"
    s.shuffle_fast([0] * 4000, 1)
    assert s.capacity >= 4000 and s.capacity > cap0, "更大批次应只扩容一次"
    print("  ok: 常驻缓冲跨 100 批复用容量不变，小批不缩容，大批只增长一次")


def test_u64_path_and_old_baseline():
    n = 1000
    got = perf1.shuffle_u64(list(range(n)), 987654321)
    assert got == shuffle_spec.canonical_permutation(n, 987654321)
    # 旧基线符号仍在且 n=0 已防护、同种子确定
    old = (ctypes.c_int * 64)(*range(64))
    perf1._LIB.p1_shuffle(old, 64, 7)
    o1 = list(old)
    old2 = (ctypes.c_int * 64)(*range(64))
    perf1._LIB.p1_shuffle(old2, 64, 7)
    assert list(old2) == o1 and sorted(o1) == list(range(64))
    zero = (ctypes.c_int * 0)()
    perf1._LIB.p1_shuffle(zero, 0, 1)  # 不得除零崩溃
    print("  ok: u64 路径与规范一致；旧 p1_shuffle 基线确定性/排列/n=0 防护正常")


def main():
    tests = [(name, obj) for name, obj in sorted(globals().items())
             if name.startswith("test_") and callable(obj)]
    print(f"== tests/test_shuffle.py：{len(tests)} 组验收 ==")
    for name, fn in tests:
        print(f"\n[{name}]")
        fn()
    print("\n全部洗牌验收通过 ✓")


if __name__ == "__main__":
    main()
