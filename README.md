# mini-perf-lab1

排序与查找，二十个慢实现 + ctypes 绑定 + 基线。

```
make test
make bench
```

## 两段归并（服务端批处理路径）

`p1_merge_sorted` 原先是 O(na*nb) 的逐元素插入版，两段各一千条要一百多微秒。
现在改为 `src/p1_merge_fast.c` 的线性归并（按名次切 4 段并发推进，无堆分配），
并由 `src/p1_merge_par.c` 在两段合计 >= 100 万条时按名次切段多线程归并。

- C 接口：`include/p1_merge_fast.h`（`p1_merge_pair` / `p1_merge_packed`）、
  `include/p1_merge_par.h`（`p1_merge_pair_par`）
- Python 批处理：`python/merge_batch.py`（`BatchMerger`，整批两次封送）
- 服务端与基准表：`python/server.py`、`python/benchmark_store.py`
- 前端：`python3 -I bench/run_server.py` 后打开 <http://127.0.0.1:8000/>
- 验收基准：`make bench`（`bench/bench_merge.py`），耗时落 `bench/benchmark.db`
- CLI 导出：`python3 -I bench/report.py`
