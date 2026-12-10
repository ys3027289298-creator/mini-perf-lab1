# mini-perf-lab1

排序与查找的慢实现基线 + ctypes 绑定 + 工程级快速例程 +
**确定性种子洗牌（服务端采样路径）** + 服务端采样表/HTTP/前端闭环。

```
make test     # C 测试（含洗牌金向量/排列/性能闸门）+ Python 验收/封送/服务闭环
make bench    # 旧基线 + 洗牌验收基准(--check) + 2k→1M 逐档规模扫描(--check)
```

---

## 洗牌事故与修复（本仓库当前主线）

### 事故现象

同一个种子把同一批数据打乱两次，结果不一样；换一台机器又是另一套顺序。
上游按打乱结果做分片，同一批数据两次被分到不同片，下游核对对不上。
剖析采样还发现：旧路径**每打乱一个位置都重新取一个与总条数同量级的随机步**
（每个位置都在整个 `[0, n)` 里取下标，而不是在逐档缩小的剩余区间里做
Fisher–Yates），且随机源依赖进程/平台（语言运行时或 libc 的 RNG、
未注入落库种子）。

### 修复：与环境无关的确定性洗牌核心

新增 `src/p1_shuffle_fast.c` / `include/p1_shuffle_fast.h`，把洗牌定义成
固定的纯整数过程，**同 `(seed, n, 输入)` 在任何机器、编译器、进程下逐元素相同**：

1. PRNG 固定为 **SplitMix64**，状态初值就是种子；所有运算走 `uint64_t`
   回绕（C 标准明确定义），不调用 `rand/random`、不读时间、不碰指针/地址、
   无全局可变状态、函数内零堆分配；
2. 洗牌用 **Fisher–Yates（Knuth）降序**：`i = n-1 … 1`，第 i 步只在
   `[0, i]`（长度 `b = i+1`，逐档缩小）取 `j` 并交换 `a[i]`/`a[j]`；
3. `[0, b)` 用 Lemire 高位乘法 `j = (uint64_t)((__uint128_t)r * b >> 64)`，
   无运行时除法，桶计数差 ≤ 1（偏置 < 2⁻⁶⁴ 量级，分片均匀性足够）；
4. 每步只是交换，n−1 次交换后必然是输入的一个排列——**每个元素出现且仅出现一次**；
   `n == 0` 安全返回，`n == 1` 不做任何写操作（结果不变）。

同一规范算法在 `python/shuffle_spec.py` 里有逐位对应的纯 Python 实现，
并生成 `tests/shuffle_golden.json` 金向量（含 n=1/8/16/64/2000 与
64 位大种子）。C/ctypes 输出与金向量三方对拍；另用
`tests/golden_crosscheck.py` 在**独立子进程**里加载同一个 `.so` 对拍；
并用 clang `-O0/-O2` 编译核心验证了跨编译器金向量一致。换机器时
`python3 -I tests/golden_crosscheck.py 2000 20261210` 与金向量比对即可。

旧的 `p1_shuffle`（LCG + 每位置全量 `s % n` 的朴素形态）保留在
`src/perf1.c` 作为事故形态基线与剖析对照，仅补了 `n == 0` 除零防护；
服务端采样路径不再使用它。

### 封送纪律：两千条整批只过两次封送

`python/perf1.py` 在旧的逐条接口之外新增：

- `perf1.shuffle(seq, seed)`：list → 原生 `array('i')`（封送 1）→
  一次 C 洗牌入口 → `list(...)`（封送 2），整批恒为两次批量搬运；
- `perf1.BatchShuffler`：常驻、只扩不缩的原生缓冲，三条路径
  （`shuffle_buffer(array)` 零拷贝原地 / `load()+shuffle()+to_list()`
  两步边界 / `shuffle_fast(list)` 便捷封装），每批恰好一次 C 入口；
- `perf1.shuffle_u64(seq, seed)`：64 位 ID 批的 `array('Q')` 路径。

`tests/marshal_check.py` 在 ctypes 库对象上装计数探针，实测
n=2000/20000/200000/1000000 时 C 洗牌入口都恰为 1 次、批量封送恒为 2 次，
与 n 无关；对照旧写法 `(c_int*n)(*data)` + `list(arr)` 是 2n 次元素级转换。

### 服务端采样闭环（种子落库 + 前端看每批条数）

- `python/server.py`：`SamplingStore` 用标准库 sqlite 维护 **`sample_batch`
  采样表**，每批落 `batch_no / seed(十进制+hex) / n / shuffled(=n) /
  sample_k / elapsed_us / 封送分段耗时 / algo / created_at`；
  `SamplingService` 持有常驻 `BatchShuffler`（加锁串行化）跑批并计时落库；
  `make_server` 提供 `GET /health`、`GET /samples?limit=`（别名
  `/batches`、`/benchmarks`）、`GET /stats`、`GET /`（仪表盘），
  以及 `POST /samples`（body `{"n":2000,"seed":123}` 或 `{"data":[...]}`，
  返回元数据与前 10 条预览并落库）。
- `bench/run_server.py`：连跑若干批（种子 = `--seed-base + 批次号`）、
  写 `build/sample.db`、起 HTTP 服务。
- `bench/index.html`：暗色仪表盘，卡片显示批次数/累计打乱条数/不同种子数/
  平均耗时，表格逐批显示种子（hex）、条数 n、打乱数、采样 k、耗时与
  按 5 ns/条线性折算的预算判定，并可填种子触发跑批。
- `tests/test_shuffle_server.py`：跑批 → 查表 → HTTP 读回 →
  **同种子两次运行的 8 分片布局逐片相同、换种子布局改变** 的端到端闭环。
- `bench/shard_reconcile.py`：事故复现脚本——本进程 C 绑定 vs 全新子进程
  vs 金向量三方一致、分片对齐；并演示不注入落库种子的 `random.shuffle`
  两次顺序/分片漂移的旧事故形态。

### 验收结果（本机 gcc 13 -O2，Ryzen 9700X，WSL2，`make test` / `--check`）

| 需求条目 | 验证方式 | 实测 |
|---|---|---|
| 两千条整批只过两次封送 | `tests/marshal_check.py` 探针计数 | 批量封送恒 2 次、C 入口恒 1 次；n 到 1M 不变 |
| 打乱一次 ≤ 10 µs（n=2000） | `bench/bench_shuffle.py` A0/A1，500 次 | C 核心 med **≈3.2 µs** / min 3.1 µs；`shuffle_buffer` 包装 med **≈3.8 µs** |
| 一百万条 ≤ 10 ms | 同上，15 次 | C 核心 med **≈2.5 ms** / min 2.1 ms；包装 ≈2.3 ms（余量约 4×） |
| 同种子两次结果相同 | `tests/test_shuffle.py` + C 测试 + 跨进程 | 连跑 10 次、三条绑定路径、两个独立进程全部逐元素一致 |
| 不同种子结果不同 | 种子 0..63 @n=64 两两不同；10 个代表种子 @n=2000 | 全部区分（含 64 位大种子） |
| 每个元素出现且仅出现一次 | 直方图 + Counter/`sorted` 对拍 | 6 种分布 × 11 个规模（含负数/重复）+ 1k→1M 八档全过 |
| 条数逐档放大到 1M 都达标 | `bench/scale_sweep.py --check` | 13 档全对；2k 3.2 µs ✓、1M 2.5 ms ✓；约 1.4–2.6 ns/元素，近线性 |
| 条数为 1 结果不变 | C + Python 多值多种子 | 任意 int 值、任意种子均原样；n=0 不崩 |
| 种子落采样表 / 前端看每批条数 | `tests/test_shuffle_server.py` + 手工 curl | sqlite `sample_batch` 行含 seed/n/shuffled；`/samples`、`/stats`、仪表盘、POST 全通 |

内存安全：`make MODE=asan test`（ASan+UBSan）C 测试全部通过、无报错；
新洗牌核心无堆分配。旧的 60 余个排序/查找慢实现与 `bench/bench.py` 基线保持可用。

> 计时口径说明：10 µs / 10 ms 是**洗牌核心（数据已在常驻原生缓冲）**的预算；
> list↔list 便捷路径额外含两次批量封送（n=2000 约 35 µs、n=1M 约 60 ms，
> 主要是 Python 侧 `array` 构造与 `list` 转换），这正是“两次封送”约束
> 要控制的边界成本，而不是洗牌算法本身。

## 目录与命令

```
include/perf1.h              旧 60+ 例程声明
include/p1_shuffle_fast.h    新确定性洗牌核心声明与算法契约
src/perf1.c                  旧慢实现 + 旧 p1_shuffle 朴素基线（n=0 已防护）
src/p1_shuffle_fast.c        SplitMix64 + Fisher-Yates + Lemire 映射（C11）
python/perf1.py              ctypes 绑定：旧接口 + shuffle/BatchShuffler/shuffle_u64
python/shuffle_spec.py       规范参考实现 + 金向量生成器
python/server.py             SamplingStore/SamplingService/make_server（sqlite + HTTP）
tests/test_perf1.c           旧例程 C 自检（make test 第一项）
tests/test_shuffle_fast.c    洗牌 C 测试：金向量/确定性/排列/边界/种子/性能闸门/ASan 友好
tests/test_shuffle.py        洗牌 Python 验收（也可 pytest）
tests/marshal_check.py       两次封送 + C 入口计数、规模无关性
tests/test_shuffle_server.py 服务端采样表 + HTTP + 分片一致性闭环
tests/golden_crosscheck.py   跨进程/跨机器金向量驱动
tests/shuffle_golden.json    固定金向量（跨机器复现锚点）
bench/bench.py               旧慢实现基线
bench/bench_shuffle.py       洗牌验收基准（--check 硬闸门）
bench/scale_sweep.py         1→1M 逐档扫描（--check）
bench/profile_marshal.py      封送/核心/包装/旧基线成本剖析
bench/shard_reconcile.py     事故复现：三方一致 + 分片对齐 + 旧路径漂移对照
bench/run_server.py          启动采样洗牌服务与仪表盘
bench/index.html             前端监控页
```

```bash
make test                 # 全量：C 自检 + 洗牌 C/Python/封送/服务测试
make bench                # 旧基线 + 洗牌验收 + 规模扫描（带 --check）
make MODE=asan test       # ASan/UBSan 下跑 C 测试
python3 -I bench/bench_shuffle.py          # 看完整验收数字
python3 -I bench/scale_sweep.py            # 逐档扫描
python3 -I bench/profile_marshal.py        # 封送与各路径剖析
python3 -I bench/shard_reconcile.py        # 事故复现/分片核对
python3 -I bench/run_server.py --port 8000 # 起服务，浏览器开 http://127.0.0.1:8000/
python3 -I tests/golden_crosscheck.py 2000 20261210   # 跨机器对拍金向量
```
