# -*- coding: utf-8 -*-
"""快速去重的 Python 层测试：正确性、顺序、封送次数。

直接运行：python3 tests/test_dedup_fast.py
"""
import array
import ctypes
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1


def ref_dedup(seq):
    """纯 Python 稳定去重参考：保留首次出现顺序。"""
    seen = set()
    out = []
    for v in seq:
        if v not in seen:
            seen.add(v)
            out.append(v)
    return out


def check(cond, msg):
    if not cond:
        print("FAIL:", msg)
        raise SystemExit(1)


def main():
    fails = 0

    # 1. 基本顺序保留
    data = [1, 1, 2, 2, 3, 1, 1, 4, 4, 4]
    check(list(perf1.dedup_fast(data)) == [1, 2, 3, 4], "基本顺序保留")

    # 2. 空、单元素、全相同、全不同
    check(len(perf1.dedup_fast([])) == 0, "空输入")
    check(perf1.dedup_fast([42]).to_list() == [42], "单元素")
    check(perf1.dedup_fast([7] * 5000).to_list() == [7], "全相同只留一个")
    check(perf1.dedup_fast(range(5000)).to_list() == list(range(5000)), "全不同一个不少")

    # 3. 边界值
    edge = [-(2 ** 31), 2 ** 31 - 1, 0, -1, -(2 ** 31), 2 ** 31 - 1]
    check(list(perf1.dedup_fast(edge)) == [-(2 ** 31), 2 ** 31 - 1, 0, -1], "int32 边界值")

    # 4. 随机对照，多组、多种重复率
    rng = random.Random(20261211)
    for trial in range(200):
        k = rng.randint(1, 3000)
        span = rng.choice([1, 2, 7, k // 3, k, k * 2])
        data = [rng.randint(-span, span) for _ in range(k)]
        got = list(perf1.dedup_fast(data))
        check(got == ref_dedup(data), "随机对照 trial=%d k=%d" % (trial, k))

    # 5. array('i') 零拷贝路径：输入不被修改
    buf = array.array("i", data)
    snapshot = buf[:]
    _ = perf1.dedup_fast(buf)
    check(buf == snapshot, "零拷贝输入被改写了")

    # 6. 大集合：100 万随机值
    big = [(v * 1103515245 + 12345) & 0x7fffffff for v in range(1_000_000)]
    got = perf1.dedup_fast(big)
    check(len(got) == len(set(big)), "100 万条数不对")
    check(list(got) == ref_dedup(big), "100 万顺序不对")

    # 7. 会话：批间 reset 隔离、removed 计数、扩容
    with perf1.DedupSession(cap_hint=8) as sess:
        out, removed = sess.run([5, 5, 5, 2, 9, 2])
        check(list(out) == [5, 2, 9] and removed == 3, "会话第一批")
        out, removed = sess.run([9, 7, 5, 7, 9])
        check(list(out) == [9, 7, 5] and removed == 2, "reset 后未隔离干净")
        out, removed = sess.run([1] * 10000)
        check(list(out) == [1] and removed == 9999, "会话扩容路径")
        check(sess.bytes() > 0, "表字节数观测")
        # 全不同数据才会真正撑大哈希表（表按不同值数扩容，不看输入条数）
        out, _ = sess.run(range(10000))
        check(len(out) == 10000 and sess.capacity() >= 10000, "表容量观测")
        check(len(sess._out) >= 10000, "输出缓冲扩容")

        # 复用缓冲：result 持有底层缓冲引用，下一次 run 复用同一块内存，
        # 旧 result 记住的长度不变，但其底层槽位已被新批覆盖（文档约定的失效语义）
        r1, _ = sess.run([11, 22, 33])
        check(r1.to_list() == [11, 22, 33], "复用缓冲第一批")
        r2, _ = sess.run([44, 55])
        check(r2.to_list() == [44, 55], "复用缓冲第二批")
        check(r1.buffer is r2.buffer, "两批结果共用同一块输出缓冲")
        check(r1[0] == 44 and r1[1] == 55, "旧 result 底层槽位已被新批覆盖")
        check(len(r1) == 3 and len(r2) == 2, "各 result 记住自己的长度")

    # 7b. DedupResult 缓冲协议与零拷贝：buffer 指向同一块内存，可直接落库
    r = perf1.dedup_fast(array.array("i", [1, 2, 2, 3]))
    check(r == [1, 2, 3], "DedupResult 相等比较")
    check(r[0] == 1 and r[-1] == 3, "DedupResult 索引（含负索引）")
    raw = bytes(memoryview(r.buffer))
    check(len(raw) == 4 * len(r.buffer), "底层缓冲可按字节读取")
    check(r.to_array() == array.array("i", [1, 2, 3]), "转 array")
    # 迭代两次结果稳定（不像普通迭代器会耗尽）
    check(list(r) == [1, 2, 3] and list(r) == [1, 2, 3], "可重复迭代")
    check(bool(r) is True and bool(perf1.dedup_fast([])) is False, "布尔语义")
    hashable = True
    try:
        hash(r)
    except TypeError:
        hashable = False
    check(not hashable, "可变视图不应可哈希")

    # 8. 封送审计：整批 FFI 只过一次（输入视图、输出批量各一次封送，共两次）
    real_fast = perf1._LIB.p1_dedup_fast
    calls = {"n": 0}

    def counting_fast(inp, n, out):
        calls["n"] += 1
        return real_fast(inp, n, out)

    perf1._LIB.p1_dedup_fast = counting_fast
    try:
        batch = array.array("i", ((i * 37) % 1000 for i in range(2000)))
        r = perf1.dedup_fast(batch)
        check(calls["n"] == 1, "FFI 调用次数=%d，应为 1" % calls["n"])
        check(len(r) == 1000, "封送审计批结果不对")
    finally:
        perf1._LIB.p1_dedup_fast = real_fast

    print("test_dedup_fast: all checks passed")


if __name__ == "__main__":
    main()
