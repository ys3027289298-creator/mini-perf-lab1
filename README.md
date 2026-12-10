# mini-perf-lab1

排序与查找，二十个慢实现 + ctypes 绑定 + 基线。

```
make test
make bench
```

## 确定性种子采样（`p1_sample_k` / `p1_sample_batches`）

基线 `p1_sample_k` 是「整组 `malloc`+`memcpy` + 全量 Fisher-Yates 洗牌」：
O(n) 时间、O(n) 堆，Python 侧每调一次重建 ctypes 数组、逐次封送。
n 从 2k 加到 20k 耗时线性涨 10 倍，2k 条抽 10 个端到端约 100 µs。

现在的实现：

- **只抽 k 个，不碰其余 n−k 个**：SplitMix64 确定性随机流（纯整数、跨平台同 seed 同结果），
  拒绝采样消除取模偏差；k≤32 走栈上小表查重（**零堆分配**），k 更大走 n/8 字节位图
  （堆占用 ≤ 输入的 3.125%，限额 10%）。
- **无放回**：抽到的下标互不相同；结果保证都在原数据里。
- **整批两次封送**：`p1_sample_batches` 一次调用处理 B 个 `(seed, k)` 批次，
  spec 数组进 C 一次、结果 out 回 Python 一次；输入数据缓冲经 `as_int_buffer`
  驻留原生侧，跨批次不重复封送。
- 种子即采样表主键：同 seed 任意进程、任意次调用结果一致，可落库复现每批的十个。

### 用法

```python
import perf1

buf = perf1.as_int_buffer(data)          # 数据一次性驻留原生内存
perf1.sample_k(buf, len(data), 10, seed) # 单批

groups = perf1.sample_batches(buf, len(data), [(seed1, 10), (seed2, 10), ...])
# 整批只过两次封送，返回按批次切好的 list[list[int]]
```

### 验收（`make bench-sample`，本机实测）

| 指标 | 要求 | 实测 |
|---|---|---|
| 单次 C 调用 n=2k | ≤5 µs（目标 2 µs） | ~0.5–0.8 µs |
| 单次 C 调用 n=1M | ≤10 ms | ~0.5 µs（k=10） |
| 2k→20k 耗时增长 | 不再 10× | ~0.7–1.0×（与 n 无关，只取决于 k） |
| 端到端加速（服务端批量口径） | ≥500× | 2000×+ |
| 封送次数 | 整批 2 次 | 原生入口 B 批仅 1 次调用 + 1 次回读 |
| 堆占用 | ≤ 输入 10% | k≤32 为 0；大 k 为 3.125% |
| 确定性 | 同 seed 相同、异 seed 不同 | 跨进程一致 |
| 均匀性 | 无系统偏差 | 卡方 χ²/df ≈ 1.0（素数/2 的幂/百万级） |

> 加速比口径说明：微基准里两个 C 函数对调，小 n 下基线 C 本身不算慢，只有 ~10²×；
> 服务端真实路径的成本大头是 Python 每批重建 n 数组 + 逐次封送，按端到端批量工作负载
> 对照（旧 ~100 µs/批 → 新 ~0.05 µs/批）才有 500× 以上。两种数字 `bench_sample.py` 都给出。

## 测试

```
make test                 # 原 60+ 例程自检 + 采样正确性 + calloc 拦截（验证零堆路径）
make test MODE=asan       # 同样三套，过 AddressSanitizer/UBSan
```

`test_sample_trap` 拦截 `calloc` 使其失败：k≤32 的采样仍须正确返回，
证明常态（k=10）路径完全不依赖堆分配。
