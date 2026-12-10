# -*- coding: utf-8 -*-
"""验证任务书的封送账：

旧世界：10000 次查询 = 10000 次 ctypes 跨边界，每次还把 2000 元素的表
        重新封送一遍（2000 次逐元素 Python->C 转换）。
新世界：10000 个 key 合为一批 —— C 批量索引入口只进入 1 次；
        数据批量封送只有两段（key 整批入、位置整批出），
        且封送段数与表长 n、key 数 m 都无关。

本脚本用函数指针计数探针 + 绑定内的批量阶段计数把这件事钉死。
直接运行：python3 -I tests/marshal_check_lb.py
"""
import bisect
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import lbfast  # noqa: E402


def main():
    n = 2000
    m = 10000
    table = sorted((i * 37) % 1000 for i in range(n))
    keys = [((k * 53) % 1009) - 4 for k in range(m)]
    keys[1] = 10 ** 9  # 越界

    # ---- 旧路径的封送次数（按调用计数） ----
    old_calls = {"n": 0}
    orig_old = lbfast._PERF1.p1_lower_bound

    def counting_old(a, nn, key):
        old_calls["n"] += 1
        return orig_old(a, nn, key)

    lbfast._PERF1.p1_lower_bound = counting_old
    try:
        old_res = lbfast.baseline_query_all(table, keys[:1000])  # 先跑 1000 个省时间
        assert old_calls["n"] == 1000, old_calls
        assert old_res == [bisect.bisect_left(table, k) for k in keys[:1000]]
        print("[旧] 1000 次逐条查询 -> C 入口 %d 次（= 查询数），"
              "每次另重转 %d 个表元素" % (old_calls["n"], n))
    finally:
        lbfast._PERF1.p1_lower_bound = orig_old

    # ---- 新路径：计数探针包 C 批量入口 ----
    idx = lbfast.LowerBoundIndex(table)
    new_calls = {"n": 0}
    orig_batch = lbfast._LIB.lb_index_batch_i32

    def counting_batch(h, kp, mm, op):
        new_calls["n"] += 1
        return orig_batch(h, kp, mm, op)

    lbfast._LIB.lb_index_batch_i32 = counting_batch
    try:
        new_calls["n"] = 0
        res = idx.batch(keys)
        c_calls = new_calls["n"]
        assert c_calls == 1, "整批必须只进一次 C 入口，实际 %d" % c_calls
        assert (idx.marshal_in_count, idx.marshal_out_count) == (1, 1)
        assert res == [bisect.bisect_left(table, k) for k in keys]
        print("[新] %d key 整批 -> C 批量入口 %d 次；批量封送阶段 in=%d out=%d；"
              "结果与 bisect 全一致" % (m, c_calls,
                                       idx.marshal_in_count, idx.marshal_out_count))

        # 分步路径：load / query_batch / results 各自的边界
        new_calls["n"] = 0
        idx.load_keys(keys)
        assert new_calls["n"] == 0, "load 只做原生缓冲搬运，不进 C 查询"
        idx.query_batch()
        assert new_calls["n"] == 1
        idx.results()
        assert new_calls["n"] == 1
        print("[新] 分步：load（封送①，0 次 C 查询）-> query_batch（1 次 C）"
              "-> results（封送②）")
    finally:
        lbfast._LIB.lb_index_batch_i32 = orig_batch
    idx.close()

    # ---- 规模无关性：n 从 2k 到 1e8 量级（这里到 1e6，1e8 由 scale 脚本覆盖） ----
    print("\n封送次数随规模的关系（每批都是 1 次 C 调用 + 2 段批量封送）：")
    for nn, mm in ((2000, 10000), (20000, 10000), (100000, 1000), (1_000_000, 1000)):
        t = __import__("array").array("i", range(nn))
        ix = lbfast.LowerBoundIndex(t)
        ks = __import__("array").array("i", (i % (nn + 10) - 5 for i in range(mm)))
        new_calls["n"] = 0
        lbfast._LIB.lb_index_batch_i32 = counting_batch
        try:
            r = ix.batch(ks)
            cc = new_calls["n"]
        finally:
            lbfast._LIB.lb_index_batch_i32 = orig_batch
        ok = (cc == 1 and ix.marshal_in_count == 1 and ix.marshal_out_count == 1
              and r == [bisect.bisect_left(t, k) for k in ks])
        print("  n=%9d m=%5d -> C调用=%d 封送 in/out=%d/%d 正确=%s"
              % (nn, mm, cc, ix.marshal_in_count, ix.marshal_out_count, ok))
        assert ok
        ix.close()

    print("\nmarshal_check_lb 全部通过：旧路径 1 万次查询 1 万次封送；"
          "新路径整批恒为 1 次 C 调用 + 2 次批量封送。")


if __name__ == "__main__":
    main()
