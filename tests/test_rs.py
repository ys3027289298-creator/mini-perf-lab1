# -*- coding: utf-8 -*-
"""区间和专题的 Python/ctypes 验收：正确性差分 + “整批两次封送”动态计数。

直接运行：python3 -I tests/test_rs.py
退出码非 0 表示有验收项失败。不依赖 numpy / 第三方包。

覆盖题面硬线：
  * 结果与逐项相加完全一致（Python 内置 sum 任意精度参考，数千组随机区间、
    多种分布、含负数/INT32 极值/空数组）；
  * 空区间返回 0（l==r，含首尾）；
  * 一万个区间整批只过两次封送（p1_rs_build 1 + p1_rs_batch 1），
    且次数不随区间数 100/10000/50000 增长；
  * 旧基线逐条路径确实是 K 次 FFI 进入（对照“一万次一万次封送”）。
"""
import array
import ctypes
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "python"))

import perf1          # noqa: E402
import range_sum as rs  # noqa: E402
from range_sum import RangeSumTable, FFI_CALLS, reset_call_counter  # noqa: E402

FAILS = []
CHECKS = 0


def check(name, cond, detail=""):
    global CHECKS
    CHECKS += 1
    print(("  PASS " if cond else "  FAIL ") + name + (("  -- " + detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def lcg_pairs(n, k, seed):
    """确定性生成 k 个合法半开区间 [l,r)，用独立 LCG，不依赖 random 状态。"""
    s = seed & 0xffffffff
    pairs = []
    for _ in range(k):
        s = (s * 1103515245 + 12345) & 0xffffffff
        l = s % (n + 1)
        s = (s * 1103515245 + 12345) & 0xffffffff
        r = s % (n + 1)
        if l > r:
            l, r = r, l
        if l == r:
            r = l + 1 if l < n else l
        if r > n:
            r = n
        pairs.append((l, r))
    return pairs


def ref_sums(data, pairs):
    """题面口径的逐项相加参考：Python 任意精度 sum(切片)。"""
    return [sum(data[l:r]) for l, r in pairs]


def test_fixed_and_empty():
    print("[1] 固定向量与空区间")
    data = [1, -2, 3, -4, 5, 6]
    with RangeSumTable(data) as t:
        check("固定总量 [0,6)=9", t.query(0, 6) == 9, str(t.query(0, 6)))
        check("固定 [1,4)=-3", t.query(1, 4) == -3)
        check("固定 [3,6)=7", t.query(3, 6) == 7)
        for i in range(7):
            check("空区间 [%d,%d)=0" % (i, i), t.query(i, i) == 0)
        got = t.batch_pairs([(2, 2), (0, 0), (6, 6), (0, 6), (5, 6)])
        check("批量中空区间与总量", got == [0, 0, 0, 9, 6], str(got))
        check("heap_bytes 为前缀主体+小头部",
              (6 + 1) * 8 <= t.heap_bytes() <= (6 + 1) * 8 + 64,
              str(t.heap_bytes()))

    # 空数组：建表不报错，所有查询为 0
    with RangeSumTable([]) as t0:
        check("n=0 query(0,0)=0", t0.query(0, 0) == 0)
        check("n=0 batch 空列表", t0.batch_pairs([]) == [])
        check("n=0 heap_bytes=头部", t0.heap_bytes() >= 16, str(t0.heap_bytes()))


def test_differential():
    print("[2] 多分布 × 多规模随机差分（对拍 Python 逐项相加）")
    rng = random.Random(20261211)
    patterns = {
        "lab_i37%1000": lambda n: [(i * 37) % 1000 for i in range(n)],
        "lab_±50": lambda n: [((i * 29) % 61) - 30 for i in range(n)],
        "rand_int32": lambda n: [rng.getrandbits(32) - (1 << 31) for _ in range(n)],
        "rand_small": lambda n: [rng.randrange(-1000, 1000) for _ in range(n)],
        "all_same": lambda n: [20261211] * n,
        "extremes": lambda n: [0x7FFFFFFF if i & 1 else -0x80000000 for i in range(n)],
        "zeros": lambda n: [0] * n,
    }
    sizes = [1, 2, 3, 31, 32, 33, 100, 2000, 5000]
    total_pairs = 0
    for pname, gen in patterns.items():
        for n in sizes:
            data = gen(n)
            pairs = lcg_pairs(n, 400 if n >= 100 else 64,
                              seed=hash(pname) & 0xffff ^ n)
            with RangeSumTable(data) as t:
                got = t.batch_pairs(pairs)
            want = ref_sums(data, pairs)
            total_pairs += len(pairs)
            if got != want:
                bad = next((i for i, (g, w) in enumerate(zip(got, want)) if g != w), -1)
                check("差分 %s n=%d" % (pname, n), False,
                      "first mismatch idx=%d pair=%s got=%r want=%r"
                      % (bad, pairs[bad] if bad >= 0 else None,
                         got[bad] if bad >= 0 else None,
                         want[bad] if bad >= 0 else None))
                return
    check("全部 7 分布 × 9 规模随机批量与 sum(切片) 完全一致", True,
          "共 %d 个区间" % total_pairs)

    # 大 n 单档：n=200000 极值数据、128 个长区间，全部与 Python 逐项相加
    # 对拍（区间平均很长，128 个已覆盖上亿次加法；更大规模的对拍在 C 侧
    # tests/test_rs.c 的 2000 个大区间与闸门 1e8 总量核对中完成）。
    n = 200000
    data = [0x7FFFFFFF if i & 1 else -0x80000000 for i in range(n)]
    pairs = lcg_pairs(n, 128, seed=999)
    with RangeSumTable(data) as t:
        got = t.batch_pairs(pairs)
    want = ref_sums(data, pairs)
    check("n=200000 极值 128 长区间全部精确（int64 不溢出）", got == want,
          "max_abs=%d" % max(abs(x) for x in got))


def test_marshal_count():
    print("[3] 封送计数：一万次求整批只过两次封送")
    n = 2000
    data = [(i * 37) % 1000 for i in range(n)]

    for k in (100, 10000, 50000):
        pairs = lcg_pairs(n, k, seed=k)
        reset_call_counter()
        t = RangeSumTable(data)          # 第 1 次 FFI：p1_rs_build
        c_build = FFI_CALLS["p1_rs_build"]
        got = t.batch_pairs(pairs)       # 第 2 次 FFI：p1_rs_batch
        c_batch = FFI_CALLS["p1_rs_batch"]
        c_query = FFI_CALLS["p1_rs_query"]
        # 结果正确性抽全量对拍（k=50000 时切片参考稍慢但可接受）
        want = ref_sums(data, pairs)
        ok = got == want
        check("K=%d 建表+批量 FFI 次数 = 1+1=2（实际 build=%d batch=%d query=%d）"
              % (k, c_build, c_batch, c_query),
              c_build == 1 and c_batch == 1 and c_query == 0
              and sum(FFI_CALLS.values()) - FFI_CALLS["p1_rs_free"] == 2,
              "FFI_CALLS=%s" % FFI_CALLS)
        check("K=%d 整批结果与逐项相加一致" % k, ok)
        t.close()

    # 表常驻后，第二个一万区间批次只新增 1 次 batch FFI
    pairs1 = lcg_pairs(n, 10000, seed=1)
    pairs2 = lcg_pairs(n, 10000, seed=2)
    reset_call_counter()
    t = RangeSumTable(data)
    t.batch_pairs(pairs1)
    calls_after_first = dict(FFI_CALLS)
    t.batch_pairs(pairs2)
    check("常驻表第二批只多 1 次 p1_rs_batch",
          FFI_CALLS["p1_rs_batch"] == 2 and FFI_CALLS["p1_rs_build"] == 1,
          str(FFI_CALLS))
    t.close()

    # 双序列接口 batch_xy 同样是一次 FFI
    reset_call_counter()
    t = RangeSumTable(data)
    los = array.array("Q", [p[0] for p in pairs1])
    his = array.array("Q", [p[1] for p in pairs1])
    # array('Q') 不是 ctypes 数组，走批量构造分支
    got = t.batch_xy(los, his)
    check("batch_xy(array Q) 一次 FFI 且结果正确",
          FFI_CALLS["p1_rs_batch"] == 1 and got == ref_sums(data, pairs1))
    t.close()


def test_naive_is_k_calls():
    print("[4] 对照：旧 p1_range_sum 逐条路径确实发 K 次 FFI")
    n = 2000
    data = [(i * 37) % 1000 for i in range(n)]
    buf = array.array("i", data)
    arr = (ctypes.c_int * n).from_buffer(buf)
    pairs = lcg_pairs(n, 10000, seed=2026)
    calls = 0
    all_ok = True
    for l, r in pairs:
        v = perf1._LIB.p1_range_sum(arr, n, l, r)
        calls += 1
        if v != sum(data[l:r]):
            all_ok = False
            break
    check("旧路径 K=10000 次逐条 FFI 调用且结果一致", calls == 10000 and all_ok,
          "calls=%d" % calls)

    # 旧便捷包装 perf1.range_sum（每次还重建 c_int 数组，即题面 40us 口径）
    v = perf1.range_sum(data, 0, n)
    check("perf1.range_sum 基线仍可用且正确", v == sum(data), str(v))
    # 新便捷入口 perf1.rs_range_sums
    got = perf1.rs_range_sums(data, pairs[:50])
    check("perf1.rs_range_sums 便捷入口正确", got == ref_sums(data, pairs[:50]))


def main():
    print("=" * 78)
    print(" test_rs.py：区间和前缀引擎 Python 验收（%s）" %
          ("python3 -I" if sys.flags.isolated else "python3"))
    print(" lib=%s" % perf1._LIB._name)
    print("=" * 78)
    test_fixed_and_empty()
    test_differential()
    test_marshal_count()
    test_naive_is_k_calls()
    print("=" * 78)
    if FAILS:
        print("test_rs.py FAIL: %d 项失败（共 %d 检查）" % (len(FAILS), CHECKS))
        for f in FAILS[:20]:
            print("  - " + f)
        return 1
    print("test_rs.py ALL PASS：%d 项检查全部通过" % CHECKS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
