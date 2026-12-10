# -*- coding: utf-8 -*-
"""事故端到端复现与修复验证：

场景：服务端采样路径按打乱结果给上游分片；种子保存在采样表。
事故表现：同一种子跑两次（或换一台机器）顺序不同 => 同一批数据落到不同片，
下游核对不上。

本脚本：
  1. 用采样表里的同一个种子，在“本进程 C 绑定”和“全新子进程加载同一 .so”
     两条执行路径上打乱同一批 2000 条；
  2. 按打乱结果切成 8 个分片，逐片比对，证明分片布局完全一致（跨进程）；
  3. 再用纯 Python 规范参考实现对拍，证明算法是跨机器可复现的固定整数过程；
  4. 对照演示旧路径（不注入固定种子的 random.shuffle）两次结果不同、分片漂移，
     复现事故现象（仅作对照，不作为验收失败）。

用法：python3 -I bench/shard_reconcile.py
"""
import os
import random
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "python"))

import perf1        # noqa: E402
import shuffle_spec  # noqa: E402

SEED = 20261211          # 模拟落库在 sample_batch.seed 的种子
N = 2000
N_SHARDS = 8
DRIVER = os.path.join(_ROOT, "tests", "golden_crosscheck.py")


def shard_layout(order, n_shards=N_SHARDS):
    """按打乱后的顺序连续切片作为上游分片（确定性分片函数）。"""
    n = len(order)
    edges = [k * n // n_shards for k in range(n_shards + 1)]
    return [list(order[edges[k]:edges[k + 1]]) for k in range(n_shards)]


def show_layout(name, layout):
    print(f"  {name}: {N_SHARDS} 片，大小={[len(s) for s in layout]}")
    for k, s in enumerate(layout):
        print(f"    shard{k}: first5={s[:5]}")


def main():
    ids = list(range(N))  # 用恒等 ID 便于逐元素核对；真实场景是任意候选 ID

    print(f"[1] 同一种子 seed={SEED}（已落采样表），n={N}，{N_SHARDS} 分片")
    order_inproc = perf1.shuffle(ids, SEED)
    assert order_inproc == shuffle_spec.canonical_permutation(N, SEED), \
        "本进程 C 结果与规范算法不一致"

    proc = subprocess.run(
        [sys.executable, "-I", DRIVER, str(N), str(SEED)],
        check=True, capture_output=True, text=True)
    order_subproc = [int(x) for x in proc.stdout.split()]
    assert order_subproc == order_inproc, "子进程（独立解释器/同一 .so）结果不一致"

    layout_a = shard_layout(order_inproc)
    layout_b = shard_layout(order_subproc)
    assert layout_a == layout_b
    show_layout("本进程 C 绑定", layout_a)
    show_layout("全新子进程 C 绑定", layout_b)
    print("  ✓ 两次执行的 8 个分片逐片完全一致：同种子 => 同顺序 => 同分片，"
          "下游可核对")

    print("\n[2] 跨实现锚点：纯 Python 规范算法 / 仓库金向量")
    golden_path = os.path.join(_ROOT, "tests", "shuffle_golden.json")
    import json
    with open(golden_path, encoding="utf-8") as f:
        golden = json.load(f)["n2000_seed20261210"]
    assert perf1.shuffle(list(range(2000)), 20261210) == golden
    print("  ✓ C/ctypes 输出与 tests/shuffle_golden.json 金向量一致；"
          "该向量由固定 SplitMix64+FY 整数算法生成，换机器重跑同一源码即得同一套")

    print("\n[3] 事故对照：旧的无固定种子路径（系统 random，种子来自 OS）")
    old_orders = []
    for _ in range(2):
        tmp = ids[:]
        random.shuffle(tmp)  # 未使用采样表里的种子；等价于事故路径的随机源
        old_orders.append(tmp)
    drift = old_orders[0] != old_orders[1]
    layouts_old = [shard_layout(o) for o in old_orders]
    shard_drift = layouts_old[0] != layouts_old[1]
    print(f"  两次 random.shuffle 顺序不同: {drift}；分片布局不同: {shard_drift}")
    if drift:
        show_layout("旧路径第 1 次", layouts_old[0])
        show_layout("旧路径第 2 次", layouts_old[1])
        print("  → 这正是“同批两次分到不同片、下游对不上”的事故形态；"
              "修复后采样路径只允许走 p1_shuffle_fast + 落库种子。")

    print("\n结论：修复后的采样洗牌满足同种子跨进程/跨实现/（按构造）跨机器一致，"
          "分片可复现；事故形态仅存在于不使用落库种子的旧随机源路径。")


if __name__ == "__main__":
    main()
