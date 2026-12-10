# -*- coding: utf-8 -*-
"""批处理分割的 Python 侧测试：正确性、封送次数、行批、分对/计数一致。

直接运行：
    python3 -I tests/test_split.py
"""
import array
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1

fails = 0


def check(name, cond, detail=""):
    global fails
    if not cond:
        fails += 1
        print(f"FAIL {name}: {detail}")
    else:
        print(f"ok   {name}" + (f"  ({detail})" if detail else ""))


def check_pair(seq, pivot, tag):
    less, ge = perf1.split(seq, pivot)
    want = sum(1 for v in seq if v < pivot)
    ok = (len(less) == want
          and len(less) + len(ge) == len(seq)
          and all(v < pivot for v in less)
          and all(v >= pivot for v in ge)
          and sorted(less + ge) == sorted(seq))
    check(tag, ok,
          f"n={len(seq)} pivot={pivot} nless={len(less)} want={want}")


def main():
    rng = random.Random(42)

    # 1) 规模 × 分布 × 基准
    for n in (0, 1, 2, 3, 17, 2000, 4000):
        dists = {
            "random": [rng.randrange(-10 ** 9, 10 ** 9) for _ in range(n)],
            "sorted": None, "reverse": None,
            "equal": [7] * n,
            "dups": [rng.randrange(-3, 4) for _ in range(n)],
        }
        dists["sorted"] = sorted(dists["random"])
        dists["reverse"] = sorted(dists["random"], reverse=True)
        for name, seq in dists.items():
            for pivot in (-10 ** 9, -1, 0, 7, 10 ** 9):
                check_pair(seq, pivot, f"{name}/n={n}")

    # 2) 空批、单元素、pivot 在两端
    s = perf1.BatchSplitter()
    s.load([])
    check("空批 split", s.split(0) == 0)
    s.load([5])
    check("单元素小于基准", s.split(6) == 1)
    s.load([5])
    check("单元素等于基准", s.split(5) == 0)

    # 3) 主路径 split_buffer：原地分割 + 返回计数
    buf = array.array("i", [9, 3, 7, 1, 5])
    nl = perf1.BatchSplitter().split_buffer(buf, 5)
    check("split_buffer 计数", nl == 2, f"nless={nl}")
    check("split_buffer 分区", all(v < 5 for v in buf[:nl]) and all(v >= 5 for v in buf[nl:]),
          list(buf))

    # 4) 批量多行：一次 C 边界处理整批，仅接受 array('i') 行（真正原地）
    rows = [(array.array("i", [rng.randrange(0, 100) for _ in range(k)]), 50)
            for k in (0, 1, 7, 2000)]
    calls = {"n": 0}
    orig = perf1._LIB.p1_partition_rows

    def probe(*a):
        calls["n"] += 1
        return orig(*a)

    perf1._LIB.p1_partition_rows = probe
    try:
        got = perf1.BatchSplitter().split_rows(rows)
    finally:
        perf1._LIB.p1_partition_rows = orig
    want = [sum(1 for v in buf if v < 50) for buf, _ in rows]
    check("split_rows 计数", got == want, f"{got} vs {want}")
    check("split_rows 只过一次 C 边界", calls["n"] == 1, f"调用 {calls['n']} 次")
    check("split_rows 分区", all(all(v < 50 for v in buf[:e]) and all(v >= 50 for v in buf[e:])
                                 for (buf, _), e in zip(rows, want)))

    # 4b) 非 array('i') 行必须报错，不能悄悄分一份临时副本（那样等于没分）
    plain = [5, 1, 9, 3]
    try:
        perf1.BatchSplitter().split_rows([(plain, 4)])
        check("split_rows 拒绝 list 行", False, "应当抛 TypeError")
    except TypeError:
        check("split_rows 拒绝 list 行", plain == [5, 1, 9, 3], "报错且原 list 未被改动")

    # 4c) pivot 越界必须报错，不能静默截断成另一个 int
    for bad in (2 ** 31, -2 ** 31 - 1):
        try:
            perf1.split([1, 2, 3], bad)
            check(f"pivot 越界拒绝 {bad}", False, "应当抛 OverflowError")
        except OverflowError:
            check(f"pivot 越界拒绝 {bad}", True)

    # 5) 整批两次封送：load（array 批量构造 + memcpy）+ tolist
    calls = {"memcpy": 0, "partition": 0}
    orig_cpy = perf1._libc.memcpy
    orig_part = perf1._PARTITION_FAST_RAW

    def cpy_probe(*a):
        calls["memcpy"] += 1
        return orig_cpy(*a)

    def part_probe(*a):
        calls["partition"] += 1
        return orig_part(*a)

    perf1._libc.memcpy = cpy_probe
    perf1._PARTITION_FAST_RAW = part_probe
    try:
        out = perf1.split([rng.randrange(-100, 100) for _ in range(2000)], 0)
    finally:
        perf1._libc.memcpy = orig_cpy
        perf1._PARTITION_FAST_RAW = orig_part
    check("一次分割只有一次 C 分割调用", calls["partition"] == 1, str(calls))
    check("批量进用一次 memcpy", calls["memcpy"] == 1, str(calls))

    # 6) 计数与逐个判断一致（含相等元素归右半）
    seq = [4, 4, 4, 5, 3, 4, 6, 4]
    less, ge = perf1.split(seq, 4)
    check("相等元素归右半", len(less) == 1 and ge.count(4) == 5, f"{less} | {ge}")

    # 7) 两半 list 是独立副本：改结果不应改变下一次 load 前的 work 内容
    s = perf1.BatchSplitter()
    lo, hi = s.split_fast([3, 1, 2], 2)
    before = s._work[:3].tolist()
    lo.append(99)
    hi.append(98)
    check("结果列表独立（改结果不影响 work）", s._work[:3].tolist() == before,
          f"{before} -> {s._work[:3].tolist()}")

    # 8) bytes 路径：bytes/bytearray/memoryview 都能分对，且恰好两次封送
    vals = [rng.randrange(-10 ** 9, 10 ** 9) for _ in range(2000)]
    raw = array.array("i", vals).tobytes()
    for label, payload in (("bytes", raw), ("bytearray", bytearray(raw)),
                           ("memoryview", memoryview(raw))):
        sp = perf1.BatchSplitter()
        sp.reset_marshal_count()
        lo_b, ge_b = sp.split_bytes(payload, 0)
        lv = array.array("i"); lv.frombytes(lo_b)
        gv = array.array("i"); gv.frombytes(ge_b)
        ok = (all(v < 0 for v in lv) and all(v >= 0 for v in gv)
              and sorted(lv.tolist() + gv.tolist()) == sorted(vals))
        check(f"split_bytes {label} 分对", ok, f"nless={len(lv)}")
        check(f"split_bytes {label} 封送次数", sp.marshal_count == 2, str(sp.marshal_count))

    # 8b) 字节数不是 4 的倍数要报错
    try:
        perf1.BatchSplitter().split_bytes(b"\x01\x02\x03", 0)
        check("split_bytes 拒绝非 4 倍数长度", False, "应当抛 ValueError")
    except ValueError:
        check("split_bytes 拒绝非 4 倍数长度", True)

    print()
    if fails:
        print(f"fails={fails}")
        return 1
    print("fails=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
