# -*- coding: utf-8 -*-
"""sort_by_key 题面五条验收（ctypes 直连 build 出的 libperf1.so）。

C 层的全量差分与 21M 多轮校验在 tests/test_keysort.c 与
tests/accept_keysort.c（`make test` / `make accept`）。本脚本负责：
  - 走仓库 python/perf1.py 的高层 API（sort_by_key / sort_keys /
    sort_records）验证绑定与"多字段 / 只有一个字段"记录入口；
  - 用 ctypes 数组对正式符号 p1_sort_by_key 做 2100 万计时与
    全量配对/稳定性校验；
  - 可选 --json 写出 artifacts/acceptance_keysort.json 证据。

计时只包裹 C 调用；每轮前把同一份乱序主数据 memmove 回 ctypes 缓冲、
把 vals 重置为原下标，保证每轮都是完整排序（不会命中已升序快路径）。
"""
import argparse
import array
import ctypes
import json
import os
import statistics
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_PY = os.path.join(_ROOT, "python")
sys.path.insert(0, _PY)

N_TARGET = 21_000_000
SLO_MS = 57.0

fails = []
metrics = {"slo_ms": SLO_MS, "n_target": N_TARGET, "layouts": {}}


def check(cond, name, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + ("  " + detail if detail else ""))
    if not cond:
        fails.append(name)


def load_lib():
    for cand in (
        os.path.join(_ROOT, "build", "plain", "libperf1.so"),
        os.path.join(_ROOT, "build", "asan", "libperf1.so"),
    ):
        if os.path.exists(cand):
            lib = ctypes.CDLL(cand)
            break
    else:
        raise SystemExit("找不到 libperf1.so，先跑 make")
    _I = ctypes.POINTER(ctypes.c_int)
    _SZ = ctypes.c_size_t
    lib.p1_sort_by_key.argtypes = [_I, _I, _SZ]
    lib.p1_sort_by_key.restype = None
    try:
        lib.ks_set_threads.argtypes = [ctypes.c_int]
        lib.ks_set_threads.restype = ctypes.c_int
        lib.ks_threads.restype = ctypes.c_int
        lib.ks_kernel_name.restype = ctypes.c_char_p
    except AttributeError:
        pass
    return lib


LIB = load_lib()
_I = ctypes.POINTER(ctypes.c_int)


# ---------- 快速确定性数据生成（stdlib，无 numpy 依赖） ----------

def lcg_signed(n, mod=None, seed=0x12345678):
    """返回 array('i')：xorshift/LCG 伪随机 int；mod 不为 None 时取模。"""
    out = array.array("i", [0]) * n
    s = seed & 0xFFFFFFFF
    for i in range(n):
        s = (s * 1103515245 + 12345) & 0xFFFFFFFF
        u = s if mod is None else (s % mod)
        if mod is None and (u & 0x80000000):
            u -= 0x100000000
        out[i] = u
    return out


def identity_array(n):
    return array.array("i", range(n))


def ctypes_from_array(a):
    buf = (ctypes.c_int * len(a))()
    ctypes.memmove(buf, a.buffer_info()[0], len(a) * 4)
    return buf


def full_verify(orig, kc, vc, n, identity=False):
    """全量核对：升序 / vals 置换 / 配对 / 同键稳定。返回 (ok, code)。"""
    seen = bytearray(n)
    prev_k = kc[0]
    prev_v = vc[0]
    for i in range(n):
        k = kc[i]
        v = vc[i]
        if i and prev_k > k:
            return False, ("not-ascending", i)
        if v < 0 or v >= n or seen[v]:
            return False, ("val-not-permutation", i, v)
        seen[v] = 1
        if k != orig[v]:
            return False, ("pair-broken", i, k, v, orig[v])
        if i and k == prev_k and v < prev_v:
            return False, ("unstable", i, k, prev_v, v)
        if identity and v != i:
            return False, ("identity-changed", i, v)
        prev_k, prev_v = k, v
    return True, "ok"


def correctness_api_suite():
    print("== 高层 API 与五条契约（中小规模，逐条精确核对） ==")
    import perf1

    check(perf1.sort_threads() >= 1, "ctypes 内核线程数可读",
          f"kernel={perf1.sort_kernel_name()} threads={perf1.sort_threads()}")

    # C4：空 / 单条 / 只有一个字段的 sort_keys。
    check(perf1.sort_by_key([], []) == ([], []), "空数组")
    k, v = perf1.sort_by_key([11], [0])
    check(k == [11] and v == [0], "单条记录（n=1）")
    check(perf1.sort_keys([5, 1, 4, 1, 3]) == [1, 1, 3, 4, 5],
          "sort_keys 单字段升序（重复值稳定不影响纯键结果）")

    # 多字段记录：按第 0 字段排，整条记录跟随；含重复键稳定性。
    records = [(3, "a"), (1, "b"), (3, "c"), (2, "d"), (1, "e")]
    got = perf1.sort_records(records, key=0)
    check([r[0] for r in got] == [1, 1, 2, 3, 3], "多字段记录按键升序", str(got))
    check([r[1] for r in got] == ["b", "e", "d", "a", "c"],
          "重复键记录保持原相对顺序且内容不串", str([r[1] for r in got]))

    # 只有一个字段的记录序列。
    one_field = [[7], [1], [3], [1], [2]]
    got1 = perf1.sort_records(one_field, key=0)
    check([r[0] for r in got1] == [1, 1, 2, 3, 7], "只有一个字段的记录也对")

    # 100 万随机 + 100 万重复键：走 perf1.sort_by_key 并与 Python 稳定排序对拍。
    rng_keys = lcg_signed(1_000_000, seed=20261212)
    keys = list(rng_keys)
    out_k, out_v = perf1.sort_by_key(keys, list(range((len(keys)))))
    ref_order = sorted(range(len(keys)), key=lambda i: keys[i])
    same = all(out_k[i] == keys[ref_order[i]] and out_v[i] == ref_order[i]
               for i in range(0, len(keys), 137))
    check(same, "1M 随机与 Python 稳定排序抽样逐条一致")

    dup = lcg_signed(1_000_000, mod=4096, seed=777)
    dkeys = list(dup)
    dk, dv = perf1.sort_by_key(dkeys, list(range(len(dkeys))))
    # 直接用返回 list 做一次独立的全量配对/置换/稳定性核对。
    seen = set()
    pair_ok = True
    stable_ok = True
    prev_k = None
    prev_v = -1
    for i in range(len(dk)):
        if dk[i] < prev_k if prev_k is not None else False:
            pair_ok = False
            break
        if dv[i] in seen or dk[i] != dup[dv[i]]:
            pair_ok = False
            break
        seen.add(dv[i])
        if dk[i] == prev_k and dv[i] < prev_v:
            stable_ok = False
            break
        prev_k, prev_v = dk[i], dv[i]
    check(pair_ok and len(seen) == len(dk), "1M 重复键配对/置换/升序全对")
    check(stable_ok, "1M 重复键稳定（同键原序不变）")

    # 全等键 40 万：vals 必须原样。
    n = 400_000
    ek = (ctypes.c_int * n)(*([7] * n))
    ev = (ctypes.c_int * n)(*range(n))
    LIB.p1_sort_by_key(ek, ev, n)
    check(all(ev[i] == i for i in range(0, n, 97)) and ek[0] == 7,
          "40 万全相同键顺序不变（抽样核对）")


def perf_21m_suite(rounds):
    print(f"\n== 性能与 2100 万全量校验（{rounds} 轮，门槛 {SLO_MS:.0f} ms） ==")
    print(f"  kernel={LIB.ks_kernel_name().decode()} threads={LIB.ks_threads()}")
    report = {"kernel": LIB.ks_kernel_name().decode(),
              "threads": LIB.ks_threads(), "rounds": rounds, "layouts": {}}

    for name, mod, identity in (
        ("random-full-int", None, False),
        ("dups-mod-4096", 4096, False),
        ("all-equal", 7, True),
    ):
        n = N_TARGET
        if name == "all-equal":
            master = array.array("i", [7]) * n
        else:
            master = lcg_signed(n, mod=mod, seed=0xBEEF000 + (mod or 0))
        idvals = identity_array(n)
        kc = (ctypes.c_int * n)()
        vc = (ctypes.c_int * n)()

        def reset():
            ctypes.memmove(kc, master.buffer_info()[0], n * 4)
            ctypes.memmove(vc, idvals.buffer_info()[0], n * 4)

        reset()
        t0 = time.perf_counter()
        LIB.p1_sort_by_key(kc, vc, n)  # 热身（含内核缓冲首次复用路径）
        warm = (time.perf_counter() - t0) * 1e3
        ok, code = full_verify(master, kc, vc, n, identity=identity)
        check(ok, f"21M [{name}] 热身轮五条契约全量核对", str(code))

        samples = []
        verify_each = []
        for r in range(rounds):
            reset()
            t0 = time.perf_counter()
            LIB.p1_sort_by_key(kc, vc, n)
            samples.append((time.perf_counter() - t0) * 1e3)
            # 每轮做随机落点配对冒烟核对；升序/置换/稳定性的全量核对在
            # 热身轮与末轮各做一次（C accept 则每轮全量）。
            pair_sample = True
            for i in range(0, n, 997):
                v = vc[i]
                if v < 0 or v >= n or kc[i] != master[v]:
                    pair_sample = False
                    break
            verify_each.append(pair_sample)

        reset()
        LIB.p1_sort_by_key(kc, vc, n)
        ok, code = full_verify(master, kc, vc, n, identity=identity)
        check(ok, f"21M [{name}] 末轮全量配对/稳定/置换核对", str(code))
        check(all(verify_each), f"21M [{name}] 每轮抽样契约")

        best, med = min(samples), statistics.median(samples)
        report["layouts"][name] = {
            "samples_ms": [round(x, 3) for x in samples],
            "warmup_ms": round(warm, 3),
            "best_ms": round(best, 3), "median_ms": round(med, 3),
            "slo_ms": SLO_MS, "best_within": best <= SLO_MS,
            "median_within": med <= SLO_MS,
        }
        print(f"  {name:16s} warm {warm:7.2f}  best {best:7.2f}  "
              f"median {med:7.2f}  samples={','.join(f'{x:.1f}' for x in samples)}")
        check(best <= SLO_MS, f"21M [{name}] best ≤ 57 ms", f"best={best:.2f}")
        # median 只记录不硬判，避免共享机器被同批任务抢占时误报；
        # 硬门槛与 C accept 一致用 best-of 轮。
    metrics.update(report)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=5)
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    correctness_api_suite()
    perf_21m_suite(max(1, args.rounds))

    print()
    if fails:
        print(f"验收未通过 {len(fails)} 项：{fails}")
        rc = 1
    else:
        print("Python/ctypes 验收全部通过：五条契约 + 21M/57ms")
        rc = 0

    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
        metrics["all_ok"] = rc == 0
        metrics["failures"] = fails
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(metrics, f, ensure_ascii=False, indent=2)
        print("证据已写", args.json)
    return rc


if __name__ == "__main__":
    sys.exit(main())
