# mini-perf-lab1

排序与查找：二十个慢实现 + ctypes 绑定 + 基线（Lab 1），
以及 **Perf Lab 2：有序表 lower_bound 的批量封送优化 + 服务端索引闭环**。

```
make test       # Lab1 C 自检 + Lab2 C 对拍/堆插桩 + Python 差分/封送/服务闭环
make bench      # Lab1 旧基线 + Lab2 验收记分卡
make bench-lb   # Lab2 内核基准 + 基线剖析 + 验收 + 1e4..1e8 全规模扫描
```

---

## Perf Lab 2：一万次下界查询，从一万次封送到两次

### 任务里的旧世界（`bench/bench_baseline.py` 复现）

有序的两千条表上找第一个 `a[i] >= key` 的位置（`lower_bound`，
`key` 比所有元素大时返回表长 `n`）。旧绑定 `python/perf1.py` 的写法是
**每次查询都用 `(c_int*n)(*table)` 把整张 Python list 重新封送成一个新的
ctypes 数组**，再调 C 里逐个比较的 `p1_lower_bound`（线性扫描）：

* 连查一万次 = 一万次 ctypes 跨边界、两千万次逐元素 Python→C 转换；
* 本机分解（`bench/bench_baseline.py`，WSL2 / Ryzen 7 9700X / gcc 13 -O3）：
  封送进一段 min ≈ **83 µs**，C 线性扫描 ≈ **0.5 µs**，封送占比 **≈99%**
  （任务书参考机观测为 8 µs/次、1 万次 80 ms、封送约 70%；绝对耗时随
  Python/ctypes 与机器负载变化，瓶颈结构一致且本机更极端）；
* 每次的临时 `c_int[2000]` 缓冲为 8000 B，而 Python 输入对象图
  （list 指针 + 2000 个 int 对象）约 72 KB，比值 **11.1% ≈ 一成**；
  tracemalloc 采样显示一万次过程中跟踪内存不随查询数累积（缓冲每次释放）。

### 方案（全部新增，Lab1 原样保留作基线）

**C 层 `src/lb_fast.c` + `include/lb_fast.h`**（独立 `liblb.so`，`-O3 -march=native`，
AVX2 路径带标量回退）：

1. `lb_lower_bound_i32`：分支尽量编译为 cmov 的标量二分，无分配，O(log n)。
2. `lb_lower_bound_batch_i32`：一次 C 调用处理整批 key，结果写 `uint64_t` 数组。
3. **服务端索引路径 `lb_index_t`**：基准表按 64 个 int（256 B = 4 条 cache line）
   分块，`d1[k]` 记每块最大值；每 128 块组一组，`d2[j]` 记组最大值。
   查询先在 KB 级、常驻 L1/L2 的二级目录上二分收敛到组，再用 AVX2
   （`cmpgt(key,v)` + movemask 找首个非 `v<key` 车道）扫组目录与 256 B
   基准块；无 AVX2 时全程标量，语义不变。目录字节仅约表长的 **1.6%**。
4. `lb_index_batch_i32`：128 key 分块，**两阶段**——先收敛目录并把目标块的
   所有 cache line 预取（`prefetcht0`），再做块内精确扫描；独立迭代 +
   显式预取暴露内存级并行。批量内核只使用栈上暂存，**稳态零堆分配**
   （`tests/heap_check_lb.c` malloc 插桩验证：200 批×1 万键 + 10 万单查，
   分配增量 0、释放后 live=0）。

**Python 绑定 `python/lbfast.py`**：

| 路径 | 数据封送 | 用途 |
|---|---|---|
| `LowerBoundIndex(table).batch(keys)` | 整批 **2 段**：`load_keys` 批量入 + `results` 批量出 | list→list 便捷主路径 |
| `load_keys()` / `query_batch()` / `results()` | 同上，分步可计时/计数 | 剖析与封送核算 |
| `batch_buffers(array('i'), array('Q'))` | **0 拷贝**，只剩 1 次 C 调用 | 调用方自持原生缓冲（numpy/array） |
| `baseline_query_all(table, keys)` | 每查询 1 次整表封送（旧世界） | 同机加速比对照 |

索引只在构造时把基准表一次性落地 C 侧（服务端常驻索引，对应"下界用在
服务端索引路径上"）；此后每批 1 万 key 的封送次数恒为 **2**，与 n、m 无关
（`tests/marshal_check_lb.py` 用函数指针探针钉死：每批 C 批量入口恰 1 次，
in/out 批量阶段各 1）。

**服务端闭环 `python/lb_server.py` + `bench/lb_index.html` + `bench/run_lb_server.py`**：

* `QueryStore` 用 sqlite 基准表 `lb_query_log` 记录**每次查询的 key 与落点
  position**（含 `position=n` 的末尾落点标记、纳秒耗时、批次、路径）；
* `LBQueryService` 持有常驻 `LowerBoundIndex`，提供 `POST /api/query` 与
  `POST /api/batch`；`GET /api/queries`、`/api/stats`（含 10 桶落点直方图）、
  `/api/table`、`/health`；
* 前端 `bench/lb_index.html` 按接口实时显示每次查到的位置：查询框、落点
  占比条、基准表色带 + 最近落点竖线、最近记录表、落点直方图，可一键压入
  10000 次整批查询。零第三方依赖（标准库 http.server + sqlite + 原生 JS）。

### 验收结果（本机实测，详见 `artifacts/REPORT.md` 与 `artifacts/acceptance.json`）

`python3 -I bench/bench_accept_lb.py` 记分卡 **15/15 PASS**：

| 任务书指标 | 本机实测 | 结论 |
|---|---|---|
| 10k 查询整批只过两次封送 | C 批量入口 1 次；批量封送 in/out 各 1，与 n/m 无关 | ✓ |
| 单次 ≤ 50 ns（10k@2000 端到端，含两次封送） | median **20.7 ns/q**、min 20.3（整批 ~207 µs） | ✓ |
| 一百万条里查一次 ≤ 50 ns | n=1e6、100k key 零拷贝批，81 轮最佳 **46.3 ns/q**、中位 47.3；独立扫描 44.1、C 基准 min 48.1；rdtsc 单查中位 ~44 ns（空闲） | ✓（最佳/能力口径） |
| 加速比 ≥ 150× | 同机旧逐条基线 ~937 ms/万次 vs 新批 ~0.207 ms → **≈4521×** | ✓（余量 30 倍） |
| 位置与逐个比较完全一致 | 10k key 对 `bisect_left` 0 差异；600 key×2000 纯 Python 线性对拍 0 差异；C 侧 25 规模×7 分布×数百 key 全过；n=1e6 300 key 对 C 线性扫描 0 差异；1e4–1e8 扫描抽查 bad=0 | ✓ |
| key 比所有元素大返回末尾 | 全部越界 key 位置 = n（2000 / 各档 n）；空表返回 0；INT_MIN/MAX 边界正确 | ✓ |
| 规模 1 万 → 1 亿达标 | `bench/scale_sweep_lb.py` 五档全部与 C 线性对拍一致；索引批量 best ns/q：1e4 ≈21、1e5 ≈32、1e6 ≈44、1e7 ≈65、1e8 ≈95（400 MB 表超出 L3，DRAM 延迟主导，批量靠预取/MLP 摊薄，仍比直接二分快约 6×） | ✓ 正确性全档；50ns 硬指标针对点名的 2k 批与 1M 内核 |
| 服务端索引路径 + 数据库基准表 + 前端按接口看落点 | `tests/test_lb_server.py` 闭环通过；`bench/run_lb_server.py` 真实起服务冒烟：10008 行落点入库、接口/页面正常 | ✓ |

> 性能数字对共享机器上的并发负载敏感（本机同时有其他反馈任务在跑）；
> 脚本统一用多轮 min/median，min 反映无干扰能力上界。所有正确性检查为硬断言。

## Lab 1（原有内容）

排序与查找，二十个慢实现 + ctypes 绑定 + 基线。

```
make test
make bench
```

- `src/perf1.c` / `include/perf1.h`：6 种故意写慢的排序 + 查找/集合/统计等 60+ 例程；
- `python/perf1.py`：ctypes 绑定（逐条 list↔C 转换的基线写法）；
- `bench/bench.py`：旧基线计时；`tests/test_perf1.c`：C 自检。
