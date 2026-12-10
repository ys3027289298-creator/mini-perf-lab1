"""服务端统计路径：生成/接收批次 -> perf1 整批 C 选择 -> 落 SQLite 基准表。"""
import os
import sys
import time
import random

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
PYDIR = os.path.join(ROOT, "python")
if PYDIR not in sys.path:
    sys.path.insert(0, PYDIR)

import perf1  # noqa: E402
from server import db  # noqa: E402

DISTRIBUTIONS = ("classic", "random", "sorted", "reverse",
                 "equal", "dups", "extremes", "custom")


def generate_data(n, distribution="classic", seed=20261211):
    """按分布生成一个 int 批次。与 C 验收里的分布同名同义。"""
    n = int(n)
    if n <= 0:
        raise ValueError("n 必须为正整数")
    if distribution == "classic":
        # 题面头条数据：(i*37) % 1000；n>1000 时周期重复
        return [(i * 37) % 1000 for i in range(n)]
    if distribution == "random":
        rng = random.Random(seed)
        return [rng.randint(-1_000_000_000, 1_000_000_000) for _ in range(n)]
    if distribution == "sorted":
        return [i - n // 2 for i in range(n)]
    if distribution == "reverse":
        return [n - i for i in range(n)]
    if distribution == "equal":
        return [42] * n
    if distribution == "dups":
        return [i % 7 - 3 for i in range(n)]
    if distribution == "extremes":
        return [(-2147483648 if i % 2 == 0 else 2147483647) for i in range(n)]
    raise ValueError("未知分布 %r" % distribution)


def normalize_request(payload):
    """把 HTTP 请求体归一成 jobs: list[(data, k, distribution)]。

    支持三种形态：
      {"specs":[{"n":2000,"k":10,"distribution":"classic","seed":1}, ...]}
      {"batches":[[...], [...]], "k":10}
      {"jobs":[{"data":[...], "k":10, "distribution":"custom"}, ...]}
    """
    jobs = []
    if isinstance(payload.get("specs"), list):
        for sp in payload["specs"]:
            n = sp.get("n", 2000)
            k = sp.get("k", 10)
            dist = sp.get("distribution", "classic")
            seed = sp.get("seed", 20261211)
            data = generate_data(n, dist, seed)
            jobs.append((data, int(k), dist))
    elif isinstance(payload.get("batches"), list):
        k_default = int(payload.get("k", 10))
        dist = payload.get("distribution", "custom")
        for data in payload["batches"]:
            if not isinstance(data, list):
                raise ValueError("batches 中每一项必须是数组")
            jobs.append((data, int(payload.get("k", k_default)), dist))
    elif isinstance(payload.get("jobs"), list):
        for j in payload["jobs"]:
            if not isinstance(j, dict) or not isinstance(j.get("data"), list):
                raise ValueError("jobs 中每一项必须含 data 数组")
            jobs.append((j["data"], int(j.get("k", 10)),
                         j.get("distribution", "custom")))
    else:
        raise ValueError("请求需要 specs / batches / jobs 之一")

    if not jobs:
        raise ValueError("没有批次")
    for data, k, _dist in jobs:
        if len(data) == 0:
            raise ValueError("空批次不支持")
        if not isinstance(k, int) or k < 0 or k >= len(data):
            raise ValueError("k=%r 越界（n=%d，k 为 0-based）" % (k, len(data)))
        for v in data:
            if not isinstance(v, int) or isinstance(v, bool):
                raise ValueError("数据必须全部是整数")
    return jobs


def run_batch_request(jobs, source="api", note=None, persist=True):
    """执行整批选择并落库。jobs 为 [(data,k,distribution), ...] 或 [(data,k)]。"""
    norm = []
    dists = []
    for j in jobs:
        if len(j) == 3:
            data, k, dist = j
        else:
            data, k = j
            dist = "custom"
        norm.append((data, int(k)))
        dists.append(dist)

    total_items = sum(len(d) for d, _k in norm)
    k_default = norm[0][1] if norm and all(k == norm[0][1] for _d, k in norm) else None

    t0 = time.perf_counter_ns()
    report = perf1.kth_batch_report(norm)
    wall_ns = time.perf_counter_ns() - t0

    run_id = None
    # 统一的接口/落库行形状：同时带 ns 与 elapsed_ns，附带分布名
    view_results = []
    for idx, (r, dist) in enumerate(zip(report["results"], dists)):
        view_results.append({
            "batch_idx": idx,
            "value": r["value"], "n": r["n"], "k": r["k"],
            "ns": r["ns"], "elapsed_ns": r["ns"],
            "engine": r["engine"], "distribution": dist,
        })

    if persist:
        run_id = db.insert_run(
            n_batches=len(norm), total_items=total_items, k_default=k_default,
            engine=report["engine"], native_calls=report["native_calls"],
            marshal_blocks=report["marshal_blocks"], total_ns=wall_ns,
            source=source, note=note)
        db.insert_records(run_id, view_results)

    return {"run_id": run_id, "report": report, "wall_ns": wall_ns,
            "total_items": total_items, "distributions": dists,
            "results": view_results}
