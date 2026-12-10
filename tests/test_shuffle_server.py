# -*- coding: utf-8 -*-
"""服务端采样闭环测试：跑批 -> 种子与每批条数落 sample_batch 表 -> HTTP 读出
-> 同一种子两次运行的分片布局完全一致（事故修复的端到端证据）。

直接运行：``python3 -I tests/test_shuffle_server.py``（Makefile 会跑）。
"""
import json
import os
import sys
import tempfile
import threading
import urllib.request

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "python"))

import perf1          # noqa: E402
import server as srv  # noqa: E402


def get(url, data=None):
    if data is None:
        req = urllib.request.Request(url)
    else:
        req = urllib.request.Request(
            url, data=json.dumps(data).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def shard_layout(order, n_shards):
    """上游按打乱结果分片的模型：把打乱后的序列连续切成 n_shards 片。

    返回每片包含的元素列表（确定性函数；order 相同则分片必然相同）。
    """
    n = len(order)
    edges = [k * n // n_shards for k in range(n_shards + 1)]
    return [order[edges[k]:edges[k + 1]] for k in range(n_shards)]


def main():
    tmp = tempfile.mkdtemp(prefix="shufflesample_")
    db = os.path.join(tmp, "sample.db")
    store = srv.SamplingStore(db)
    svc = srv.SamplingService(store)

    sizes = [2000, 2000, 5000, 20000, 2000]
    seeds = [101, 102, 103, 104, 105]
    total = 0
    print("[1] 跑 5 批，种子逐批不同并落采样表")
    for i, (n, sd) in enumerate(zip(sizes, seeds), 1):
        data = [(j * 37 + i * 101) % 1000 for j in range(n)]
        out = svc.run_batch(data, sd)
        assert out["shuffled"] == n and len(out["result"]) == n
        assert sorted(out["result"]) == sorted(data), f"第 {i} 批不是排列"
        assert out["seed"] == sd and out["seed_hex"] == "0x%016x" % sd
        # 服务路径必须与规范 C 绑定的一次性函数同结果
        assert out["result"] == perf1.shuffle(data, sd), f"第 {i} 批核心不一致"
        total += n
        print(f"  批 {i}: seed={out['seed_hex']} n={n:6d} "
              f"shuffled={out['shuffled']:6d} elapsed={out['elapsed_us']:9.2f} us row={out['id']}")

    print("\n[2] 同种子重跑：结果一致、种子再次落库（下游核对的前提）")
    data2k = [(j * 37 + 9) % 1000 for j in range(2000)]
    run_a = svc.run_batch(data2k, 20261211)
    run_b = svc.run_batch(data2k, 20261211)
    assert run_a["result"] == run_b["result"], "同种子服务两次结果不同"
    assert run_a["batch_no"] != run_b["batch_no"]
    rows = store.recent(20)
    assert len(rows) == 7, f"采样表应有 7 行，实际 {len(rows)}"
    same_seed_rows = [r for r in rows if int(r["seed"]) == 20261211]
    assert len(same_seed_rows) == 2 and all(r["shuffled"] == 2000 for r in same_seed_rows)
    print("  ok: 同 seed=20261211 两批结果逐元素相同，采样表 2 行种子记录可查")

    stats = store.stats()
    assert stats["batches"] == 7
    assert stats["total_shuffled"] == total + 4000  # run_a + run_b 各 2000
    assert stats["total_rows"] == total + 4000
    assert stats["distinct_seeds"] == 6  # 5 个批种子 + 20261211（两批同种子）
    print(f"  聚合: 批数={stats['batches']} 累计打乱={stats['total_shuffled']} "
          f"不同种子={stats['distinct_seeds']} avg={stats['avg_us']:.2f}us")

    print("\n[3] 分片核对：同种子两次运行 -> 8 个分片布局完全一致；换种子 -> 布局改变")
    layout_a = shard_layout(run_a["result"], 8)
    layout_b = shard_layout(run_b["result"], 8)
    assert layout_a == layout_b, "同种子分片布局不一致（事故未修复）"
    other = svc.run_batch(data2k, 20261212)
    layout_c = shard_layout(other["result"], 8)
    assert layout_c != layout_a, "不同种子的分片布局不应相同"
    for k, shard in enumerate(layout_a):
        assert len(shard) in (250, 251)
    print("  ok: 同种子两次的 8 片逐片相同（每片 250/251 条）；种子 +1 后布局不同")

    print("\n[4] HTTP 接口：/health /samples /stats / 与 POST /samples")
    httpd = srv.make_server(store, host="127.0.0.1", port=0, service=svc)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        health = get(f"http://127.0.0.1:{port}/health")
        assert health["status"] == "ok"
        smp = get(f"http://127.0.0.1:{port}/samples?limit=3")
        assert len(smp["samples"]) == 3 and smp["samples"][0]["seed_hex"]
        bm = get(f"http://127.0.0.1:{port}/batches?limit=1")
        assert len(bm["batches"]) == 1 and "samples" in bm
        st = get(f"http://127.0.0.1:{port}/stats")
        # 此时已落库：5 个首批 + run_a/run_b（同种子两批）+ 换种子的 other = 8 批
        assert st["batches"] == 8 and st["total_shuffled"] == total + 6000
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
            html = r.read().decode("utf-8")
        assert "洗牌" in html and "/samples" in html
        # POST：显式 identity 数据 + 种子，响应预览必须等于 C 绑定结果
        post = get(f"http://127.0.0.1:{port}/samples",
                   data={"data": list(range(64)), "seed": 1})
        assert post["shuffled"] == 64 and post["seed"] == 1
        assert post["first10"] == perf1.shuffle(list(range(64)), 1)[:10]
        # POST：只给 n，服务端造演示数据并随机种子落库
        post2 = get(f"http://127.0.0.1:{port}/samples", data={"n": 2000})
        assert post2["shuffled"] == 2000 and isinstance(post2["seed"], int)
        st2 = get(f"http://127.0.0.1:{port}/stats")
        assert st2["batches"] == 10  # 8 批历史 + 两次 POST
        print(f"  GET /health -> {health}")
        print(f"  GET /samples?limit=3 -> {len(smp['samples'])} 条；"
              f"最新批 seed={smp['samples'][0]['seed_hex']} n={smp['samples'][0]['n']}")
        print(f"  GET /stats -> batches={st['batches']} total_shuffled={st['total_shuffled']}")
        print(f"  POST /samples identity n=64 seed=1 first10={post['first10']}")
        print(f"  POST /samples n=2000 自动种子={post2['seed_hex']}；落库后批数={st2['batches']}")
    finally:
        httpd.shutdown()

    print("\n服务端采样闭环全部通过 ✓  数据库：", db)


if __name__ == "__main__":
    main()
