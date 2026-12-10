# mini-perf-lab1

排序与查找，慢实现 + ctypes 绑定 + 基线；另含一个达性能合格线的快速去重。

```
make test          # C 自检（含 ASAN：make MODE=asan test）+ Python 测试
make bench         # 原有慢实现基线
make bench-dedup   # 快速去重合格线基准
```

## 快速去重（`dedup_fast` / `DedupSession`）

旧的 `p1_dedup_sorted`、`p1_dedup_hash` 都是 O(n²) 嵌套扫描，规模翻倍耗时约 4 倍。
快速路径改用 Swiss-table 开放式寻址哈希（`src/dedup_fast.c`）：

- 紧凑 ctrl 标签 + 分离 keys，SSE2 一次比 16 个槽，无 SSE2 自动回退标量
- splitmix 风格哈希、负载上限 7/8、线性组探测、按需 2 倍扩容
- 稳定：保留每个值**第一次出现的顺序**；支持原地输出（`out == a`）
- 期望 O(n)，表堆占用约为输入不同值数的 5 字节/槽（1M 容量 ≈ 10.5 MB）

Python 绑定（`python/perf1.py`）走 buffer 协议零拷贝：

- 整批 **1 次 FFI、2 次封送**（输入视图 + 输出整批缓冲）
- `dedup_fast(seq)`：一次性，返回零拷贝 `DedupResult`（可索引/迭代/比较，
  要落地成 list 再显式 `to_list()`，热路径不付转换代价）
- `DedupSession`：服务端热路径，哈希表与输出缓冲跨批复用、批间 `reset`，
  并缓存同型输入的视图；`run(batch)` 返回 `(result, removed)`

### 合格线（`make bench-dedup`，钉核 best-of-N）

| 指标 | 合格线 | 实测 |
| --- | --- | --- |
| 整批封送 | 2 次 | 2 次（FFI 1 次） |
| 2000 条延迟 | ≤ 5 µs | 3.3–4.6 µs |
| 100 万条延迟 | ≤ 10 ms | 1.5–3.9 ms |
| 加速比（1M，对旧 O(n²)） | ≥ 1000x | 30000–78000x |
| 顺序 | 保留首次出现 | 逐元素一致 |

> 加速比是 O(n²)/O(n) = O(n) 的量，只在大规模达标：2k 处旧实现绝对耗时仅
> 亚毫秒，物理上限约 125x，1000x 拐点在约 2 万条。延迟看 2k、吞吐与加速比看 1M。
