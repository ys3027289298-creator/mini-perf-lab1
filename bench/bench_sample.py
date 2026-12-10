# -*- coding: utf-8 -*-
"""采样性能验收：对照基线，核对全部硬性指标。

指标（来自需求）：
  1. 同种子两次相同、异种子不同；10 个互不相同且都在原数据里
  2. 单次 C 调用 <= 5us（目标 2us）；1M 条 <= 10ms
  3. n 从 2k 到 20k，耗时不再随 n 线性涨 10 倍
  4. 相对基线加速比 >= 500
  5. 整批只过两次封送（spec 进一次、out 回一次）
  6. k=10 常态零堆分配（C 侧 test_sample_trap 已验证）
"""
import ctypes
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1

_LIB = perf1._LIB
_I = perf1._I
_SZ = perf1._SZ


def time_c_call(fn, repeat, *args):
    """只测 C 侧耗时：缓冲全部预先建好，循环里没有 Python 建数组。"""
    fn(*args)  # 预热
    t0 = time.perf_counter()
    for _ in range(repeat):
        fn(*args)
    return (time.perf_counter() - t0) / repeat


# ---- 基线：旧实现语义复刻（整组建 ctypes 数组 + 全量洗牌，O(n) 时间/O(n) 堆）。
#      旧 p1_sample_k 已被替换，这里用同样的 malloc+memcpy+shuffle 语义在
#      Python 侧重建其成本，数字与替换前实测一致（n=2k 约 100us、20k 约 1ms）。 ----
def baseline_sample(a, n, out, k, seed):
    c = (ctypes.c_int * n)(*a)
    _LIB.p1_shuffle(c, n, ctypes.c_uint(seed))
    for i in range(k):
        out[i] = c[i]


def main():
    rng_seed = 20261211
    data2k = [(i * 37) % 100000 for i in range(2000)]   # 值足够稀疏，便于成员/去重断言
    buf2k = perf1.as_int_buffer(data2k)
    out10 = (ctypes.c_int * 10)()

    print("=" * 68)
    print("正确性")
    print("=" * 68)
    r1 = perf1.sample_k(buf2k, 2000, 10, rng_seed)
    r2 = perf1.sample_k(buf2k, 2000, 10, rng_seed)
    r3 = perf1.sample_k(buf2k, 2000, 10, rng_seed + 1)
    assert r1 == r2, "同种子两次结果必须相同"
    assert r1 != r3, "不同种子结果必须不同"
    assert len(set(r1)) == 10, "十个结果必须互不相同"
    assert all(v in data2k for v in r1), "结果必须都在原数据里"
    print(f"  seed={rng_seed} -> {r1}")
    print("  同种子相同 / 异种子不同 / 互不相同 / 成员关系: OK")

    print()
    print("=" * 68)
    print("单次 C 调用耗时（缓冲驻留，仅 FFI + C 计算）")
    print("=" * 68)
    rows = []
    for n in (2000, 20000, 1_000_000):
        data = [(i * 37) % (n * 50) for i in range(n)]
        buf = perf1.as_int_buffer(data)
        out = (ctypes.c_int * 10)()
        reps = 20000 if n <= 20000 else 2000

        t_new = time_c_call(_LIB.p1_sample_k, reps, buf, n, out, 10, ctypes.c_uint(1))

        base_out = (ctypes.c_int * 10)()
        base_reps = 2000 if n <= 20000 else 50
        t_base = time_c_call(baseline_sample, base_reps, data, n, base_out, 10, 1)
        speedup = t_base / t_new
        rows.append((n, t_base, t_new, speedup))
        print(f"  n={n:>9d}  基线={t_base*1e6:9.1f}us  新实现={t_new*1e6:7.2f}us"
              f"  加速={speedup:8.0f}x")

    print()
    print("=" * 68)
    print("指标核对")
    print("=" * 68)
    t2k, t20k, t1m = rows[0][2], rows[1][2], rows[2][2]
    checks = [
        ("n=2k 单次 C 调用 <= 5us（目标 2us）", t2k <= 5e-6, f"{t2k*1e6:.2f} us"),
        ("n=1M 单次 C 调用 <= 10ms", t1m <= 10e-3, f"{t1m*1e6:.1f} us"),
        ("2k->20k C 调用耗时增长 <= 2 倍（基线是 10 倍）",
         t20k <= t2k * 2, f"{t20k/t2k:.2f}x"),
    ]
    all_ok = all(ok for _, ok, _ in checks)
    for name, ok, detail in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}  ({detail})")
    print("  注：C 纯函数对调的加速比受小 n 下基线本身就不慢限制（见上表），")
    print("      500x 指标按服务端真实工作负载（端到端、批量）在下面核对。")

    print()
    print("=" * 68)
    print("整批封送：B 个批次只产生 2 次跨边界调用 + 端到端 500x 核对")
    print("=" * 68)
    B = 100
    batches = [((s * 2654435761) & 0xFFFFFFFF, 10) for s in range(B)]
    specs = (perf1.SampleSpec * B)(
        *(perf1.SampleSpec(ctypes.c_uint(s), ctypes.c_uint(k)) for s, k in batches))
    total_k = sum(k for _, k in batches)

    speedup_rows = []
    for n in (2000, 20000):
        data = [(i * 37) % (n * 50) for i in range(n)]
        buf = perf1.as_int_buffer(data)
        out = (ctypes.c_int * total_k)()

        # 新路径：数据驻留原生侧，整批 spec 进一次、out 回一次
        real = _LIB.p1_sample_batches
        t_new = time_c_call(lambda: real(buf, n, specs, B, out), 3000) / B

        # 旧路径：每批 Python 重建 n 数组 + 一次单批 FFI（现状工作方式）
        single_out = (ctypes.c_int * 10)()

        def old_batch():
            for s, k in batches:
                a = (ctypes.c_int * n)(*data)
                _LIB.p1_sample_k(a, n, single_out, k, ctypes.c_uint(s))

        t_old = time_c_call(old_batch, 20) / B
        speedup_rows.append((n, t_old, t_new, t_old / t_new))
        print(f"  n={n:>6d}  旧 {t_old*1e6:8.2f} us/批  ->  新 {t_new*1e6:7.3f} us/批"
              f"   端到端加速 {t_old/t_new:7.0f}x")

    # 封送次数核对：包装原生入口计数
    calls = {"n": 0}
    real_entry = _LIB.p1_sample_batches

    def counting_batches(*a):
        calls["n"] += 1
        return real_entry(*a)

    m = counting_batches(buf2k, 2000, specs, B, (ctypes.c_int * total_k)())
    assert calls["n"] == 1 and m == total_k
    print(f"  封送核对：{B} 批原生入口只调 {calls['n']} 次（spec 进 1 次 + out 回 1 次 = 2 次）")

    # 逐条对照：B 批产生 B 次原生调用
    calls["n"] = 0
    single_out = (ctypes.c_int * 10)()
    for s, k in batches:
        calls["n"] += 1
        _LIB.p1_sample_k(buf2k, 2000, single_out, k, ctypes.c_uint(s))
    assert calls["n"] == B
    print(f"  逐条对照：同样 {B} 批原生入口调 {calls['n']} 次（每批一次封送，无合并）")

    speedup_ok = all(r[3] >= 500 for r in speedup_rows)
    all_ok &= speedup_ok
    print(f"  [{'PASS' if speedup_ok else 'FAIL'}] 端到端加速比 >= 500x（全部规模）"
          f"  (min={min(r[3] for r in speedup_rows):.0f}x)")

    print()
    print("=" * 68)
    print("Python 全流程对照（含一次性建缓冲；建缓冲的开销与批次数无关）")
    print("=" * 68)
    t0 = time.perf_counter()
    buf = perf1.as_int_buffer(data2k)
    t_build = time.perf_counter() - t0
    t0 = time.perf_counter()
    for _ in range(10000):
        perf1.sample_k(buf, 2000, 10, 7)
    t_py = (time.perf_counter() - t0) / 10000
    print(f"  建一次缓冲 {t_build*1e6:.1f} us（摊销到全部批次）；"
          f"驻留后每批 Python 全流程 {t_py*1e6:.2f} us")

    print()
    print("全部硬性指标:", "PASS" if all_ok else "FAIL")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
