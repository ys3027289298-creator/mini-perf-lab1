# -*- coding: utf-8 -*-
"""确定性洗牌的规范参考实现（纯 Python，无 ctypes）。

这里的每一步都与 ``src/p1_shuffle_fast.c`` 逐位对应：

* SplitMix64 状态推进（所有运算掩码到 64 位，等价于 C 的 uint64_t 回绕）；
* Fisher–Yates 降序交换，第 i 步的随机下标范围是 ``[0, i]``（b = i + 1）；
* 下标映射 ``j = (r * b) >> 64``，等价于 C 的
  ``(size_t)((__uint128_t)r * b >> 64)``（Lemire 高位乘法）。

因此在任何机器上，只要 Python 整数语义不变（它本来就是任意精度、
显式掩码），本模块与 C 核心对同一 (seed, n) 必然给出同一个排列。
它同时是金向量生成器：

    python3 -I python/shuffle_spec.py golden
    python3 -I python/shuffle_spec.py perm 8 1
"""
import json
import sys

MASK64 = (1 << 64) - 1
SM_C1 = 0x9E3779B97F4A7C15
SM_C2 = 0xBF58476D1CE4E5B9
SM_C3 = 0x94D049BB133111EB

# 金向量固定用例：覆盖 n=1 不变、小 n、常见种子、64 位大种子、2000 档。
GOLDEN_CASES = [
    ("n1_seed0", 1, 0),
    ("n1_seed_big", 1, 0x123456789ABCDEF0),
    ("n8_seed0", 8, 0),
    ("n8_seed1", 8, 1),
    ("n8_seed7", 8, 7),
    ("n16_seed_deadbeef", 16, 0xDEADBEEFCAFEBABE),
    ("n64_seed20261211", 64, 20261211),
    ("n2000_seed20261210", 2000, 20261210),
]


def normalize_seed(seed):
    """把任意 Python int 归一到 C uint64 入参域。"""
    return int(seed) & MASK64


def splitmix64(state):
    """推进一个 SplitMix64 状态，返回 (随机数 r, 新状态)。"""
    state = (state + SM_C1) & MASK64
    z = state
    z = ((z ^ (z >> 30)) * SM_C2) & MASK64
    z = ((z ^ (z >> 27)) * SM_C3) & MASK64
    r = z ^ (z >> 31)
    return r & MASK64, state


def bounded_index(r, bound):
    """[0, bound) 的高位乘法映射，与 C bounded_index 相同。"""
    return (r * bound) >> 64


def canonical_permutation(n, seed):
    """返回长度 n 的确定性排列（元素为 0..n-1）。"""
    n = int(n)
    perm = list(range(n))
    if n < 2:
        return perm
    state = normalize_seed(seed)
    for i in range(n - 1, 0, -1):
        r, state = splitmix64(state)
        j = bounded_index(r, i + 1)
        perm[i], perm[j] = perm[j], perm[i]
    return perm


def canonical_shuffle(seq, seed):
    """对任意序列做规范确定性洗牌，返回新 list（不改输入）。"""
    out = list(seq)
    n = len(out)
    if n < 2:
        return out
    state = normalize_seed(seed)
    for i in range(n - 1, 0, -1):
        r, state = splitmix64(state)
        j = bounded_index(r, i + 1)
        out[i], out[j] = out[j], out[i]
    return out


def golden_vectors():
    return {name: canonical_permutation(n, seed) for name, n, seed in GOLDEN_CASES}


def _main(argv):
    if len(argv) == 1 or argv[1] == "golden":
        json.dump(golden_vectors(), sys.stdout, ensure_ascii=False, indent=1)
        sys.stdout.write("\n")
        return 0
    if argv[1] == "perm" and len(argv) == 4:
        n, seed = int(argv[2]), int(argv[3], 0)
        print(" ".join(str(x) for x in canonical_permutation(n, seed)))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv))
