# mini-perf-lab1

排序与查找，六十余个慢实现 + ctypes 绑定 + 基线。

```
make test
make bench
```

## 下一个排列（`p1_next_permutation`）

题面：16 个元素求下一个排列，要求结果恰好比输入大一位、完全逆序时返回失败、
元素个数不变、求过一次后元素集合不变、单次不超过 40 ns。

`p1_next_permutation` 的原实现是通用的后缀扫描 + 交换 + 翻转，对任意长度
都正确（`tests/test_perf1.c` 与 `tests/test_nextperm.c` 对拍 std::next_permutation
语义与独立枚举参考，0 处不一致），不达标的是固定长度的单次耗时：16 个元素
每次都要走三遍循环，随机数据下单次在 10–15 ns 区间上方波动。

新内核 `src/nextperm_fast.c`（`include/nextperm_fast.h`）针对 16 元素定长：

- 后缀边界用 15 次相邻比较展开求出，没有循环变量与边界回退；
- 交换点从尾部继续比较到第一个大于 `a[i-1]` 的位置，最多 15 次比较；
- 尾部翻转按边界 `i` 分成 14 种定长交换（`reverse_tail`），边界 0 之外
  全部覆盖，末尾保留一个通用函数 `np_next_permutation` 供其他长度使用。

`p1_next_permutation(int*, size_t)` 的 ABI 不变，`n == 16` 时转调
`np_next_permutation_16`，其他长度转调 `np_next_permutation`。原通用实现
保留为 `np_next_permutation_ref`，用于对拍与基线对比。

`python/perf1.py` 新增 `next_permutation_16`、`next_permutation_batch16`
（常驻缓冲一次调用推进整批行）以及 `next_permutation` / `prev_permutation`
两个通用绑定。

验证：

- `tests/test_nextperm.c`：n=0..10 三值序列穷举、16 元素二值序列穷举
  （65536 组）、16 元素随机 20 万组、从升序连续步进 200 万步，每条用例逐项
  核对返回值、结果等于独立枚举出的下一个排列、结果变大、长度不变、元素集合
  不变；批量入口与逐行结果逐字节一致。
- `tests/test_perf1.c`：补充 16 元素五项验收断言。
- `bench/nextperm_bench.c`：五类数据各 65536 行与逐位参考对拍，mismatches=0；
  用 rdtsc 逐调用计时给出单次延迟分布，另按整批摊薄给出吞吐。
- `bench/bench_nextperm.py`：五项验收同屏 PASS/FAIL，含正确性 34 项断言与
  两档计时（随机不重复、全逆序）。

实测（Ryzen 7 9700X / WSL2 / gcc 13.3，共享主机，多轮取最小值）：

| 数据 | 单次延迟 p50 | 单次延迟 p95 | 整批摊薄 |
|---|---|---|---|
| 升序 | 9.89 ns | 10.16 ns | 0.98 ns |
| 完全逆序 | 9.89 ns | 10.16 ns | 1.18 ns |
| 随机不重复 | 10.16 ns | 30.20 ns | 6.83 ns |
| 窄域重复 | 9.89 ns | 10.16 ns | 4.06 ns |
| 全部相同 | 9.89 ns | 10.16 ns | 1.19 ns |

单次延迟的 rdtsc 读数地板就在 10 ns 量级（两次 rdtsc 序列化自身约 6–8 ns），
整批摊薄是纯内核成本。两种口径都低于 40 ns 门槛。

计时口径：

- 40 ns 低于 Python 与 ctypes 单次调用地板（本机约 300 ns），所以
  `bench/bench_nextperm.py` 用整批入口，一次 Python 调用推进 65536 行，
  用整批耗时除以行数作为单行耗时；
- 纯内核的单次延迟由 `bench/nextperm_bench.c` 用 rdtsc 给出；
- 两处都取多轮最小值，同时打印中位与 p95，避免共享主机上的调度噪声。
