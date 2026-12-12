# -*- coding: utf-8 -*-
"""缺数查找五条验收：16M / 32M 个 int32，逐项断言题面要求。

运行：python3 -I bench/bench_missing.py   （先 make）

五条（一条不落才打印总体 PASS，退出码 0）：
  1. 找出来的数确实不在输入里（且等于构造时挖掉的那个）；
  2. 缺最小值 / 中间某个 / 最大值，三档位置都对（两个规模各三组）；
  3. 输入只剩两个数（区间宽 3）时也对，覆盖正/负/跨零与乱序；
  4. n=16_000_000 与 n=32_000_000 两档，单次调用延迟中位数 <= 12 ms；
  5. 输入无重复——大数组由连续 range 挖一个元素构造，唯一性由构造保证，
     小规模额外用 set 校验。

计时方法（不做“多轮取最小”）：
  每个样本用 perf_counter 只包一次 find_missing_buffer 调用（ctypes
  零拷贝，不含构造/封送数组）；warmup 后连续取 31 个单调用样本，
  打印 min/median/p95/max 与超 12ms 的样本数。门槛按“单次调用的
  中位数”判定——每个计时样本都是完整的一次调用；最差样本如实列出。
"""
import array
import os
import statistics
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))

import perf1  # noqa: E402

SIZES = (16_000_000, 32_000_000)
BUDGET_MS = 12.0
LO = 1                 # 与仓库 C 自检 [1,5] 及“1601 应有 / 1600 实有”同一起点
SAMPLES = 31
WARMUP = 5


def stats_ms(samples):
    s = sorted(samples)
    n = len(s)
    med = statistics.median(s)
    p95 = s[min(n - 1, int(round(0.95 * (n - 1))))]
    return {
        "min": s[0], "med": med, "p95": p95, "max": s[-1],
        "mean": sum(samples) / n,
        "over": sum(1 for x in samples if x > BUDGET_MS),
    }


def time_one(buf, lo, hi):
    t0 = time.perf_counter()
    got = perf1.find_missing_buffer(buf, lo, hi)
    t1 = time.perf_counter()
    return (t1 - t0) * 1e3, got


def time_calls(buf, lo, hi):
    for _ in range(WARMUP):
        perf1.find_missing_buffer(buf, lo, hi)
    samples = []
    got = None
    for _ in range(SAMPLES):
        dt, got = time_one(buf, lo, hi)
        samples.append(dt)
    return stats_ms(samples), got


def build_position_cases(n):
    """返回 {位置名: (buf, missing)}；每个 buf 是 [LO, LO+n] 挖掉一个。"""
    full = array.array("i", range(LO, LO + n + 1))  # n+1 个连续值
    cases = {}
    for name, k in (("min", 0), ("middle", n // 2), ("max", n)):
        b = array.array("i", full)
        del b[k]
        cases[name] = (b, LO + k)
    del full
    return cases


def main():
    print("kernel =", perf1.missing_kernel(), " budget = %.1f ms/single-call"
          % BUDGET_MS)
    rows = []
    ok_all = True

    def record(name, ok, detail):
        nonlocal ok_all
        ok_all = ok_all and ok
        rows.append((name, ok, detail))
        print("  [%s] %s %s" % ("PASS" if ok else "FAIL", name, detail))

    # ---- 判据 3：只剩两个数（先跑，快且独立）----
    print("\n[3] 输入只剩两个数（n=2，区间宽 3）")
    n2_cases = [
        ((2, 3), 1, 3, 1), ((1, 3), 1, 3, 2), ((1, 2), 1, 3, 3),
        ((1, 2), 0, 2, 0), ((0, 2), 0, 2, 1), ((0, 1), 0, 2, 2),
        ((0, 1), -1, 1, -1), ((-1, 1), -1, 1, 0), ((-1, 0), -1, 1, 1),
        ((-2, -1), -3, -1, -3), ((-3, -1), -3, -1, -2),
        ((-3, -2), -3, -1, -1),
    ]
    n2_ok = True
    for vals, lo, hi, expect in n2_cases:
        buf = array.array("i", vals)
        got = perf1.find_missing_buffer(buf, lo, hi)
        sound = got == expect and got not in buf
        unique = len(set(vals)) == len(vals) == 2
        if not (sound and unique):
            n2_ok = False
            print("    FAIL vals=%s [%d,%d] expect=%d got=%d sound=%s"
                  % (vals, lo, hi, expect, got, sound))
    record("n=2 三种缺席/正负跨零/无重复", n2_ok, "%d 组" % len(n2_cases))

    # ---- 判据 1/2/4：两个规模 × 三个位置 ----
    timing_by_scale = {}
    for n in SIZES:
        print("\n[1+2+4] n=%d（区间 [%d,%d]）构造三组位置…"
              % (n, LO, LO + n))
        cases = build_position_cases(n)
        pos_ok = True
        for name in ("min", "middle", "max"):
            buf, expect = cases[name]
            got = perf1.find_missing_buffer(buf, LO, LO + n)
            # 判据 1：返回值确实不在输入里（array 的包含判断是 C 遍历）
            absent = got not in buf
            # 标记参考独立再算一次，防止两条路径同错
            ref = perf1.find_missing_marker_buffer(buf, LO, LO + n)
            ok = got == expect and absent and ref == expect and len(buf) == n
            pos_ok = pos_ok and ok
            print("    缺%-6s 期望=%-9d 得到=%-9d 不在输入=%s marker=%s  %s"
                  % (name, expect, got, absent, ref, "ok" if ok else "FAIL"))
        record("n=%d 最小/中间/最大都对且返回值缺席" % n, pos_ok,
               "3 个位置 × 主路径+marker")

        # 判据 4：用“缺中间”这组做单调用分布计时（三组访存量相同）
        mid_buf, mid_expect = cases["middle"]
        st, timed_got = time_calls(mid_buf, LO, LO + n)
        timing_by_scale[n] = st
        perf_ok = st["med"] <= BUDGET_MS and timed_got == mid_expect
        record("n=%d 单次调用中位数 <= %.0f ms" % (n, BUDGET_MS), perf_ok,
               "min=%.2f med=%.2f p95=%.2f max=%.2f mean=%.2f 超线样本=%d/%d"
               % (st["min"], st["med"], st["p95"], st["max"], st["mean"],
                  st["over"], SAMPLES))
        # 释放大缓冲，避免两档同时占内存
        del cases, mid_buf

    # ---- 判据 5：无重复前提（大数组构造保证 + 显式说明）----
    print("\n[5] 输入无重复")
    dup_ok = True
    probe = array.array("i", range(100000))
    if len(set(probe)) != len(probe):
        dup_ok = False
    record("全部样例无重复（连续 range 挖一值构造；小样本 set 校验）", dup_ok,
           "大数组由 n+1 个连续整数删一个得到")

    # ---- 汇总 ----
    print("\n" + "=" * 78)
    for name, ok, detail in rows:
        print("  %-42s %-4s %s" % (name, "PASS" if ok else "FAIL", detail))
    print("=" * 78)
    for n in SIZES:
        st = timing_by_scale[n]
        print("  计时分布 n=%d: med=%.3f ms  max=%.3f ms（%d 个独立单调用）"
              % (n, st["med"], st["max"], SAMPLES))
    print("总体：", "PASS（五条全部满足）" if ok_all else "FAIL")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
