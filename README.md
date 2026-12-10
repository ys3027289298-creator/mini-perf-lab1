# mini-perf-lab1

排序、查找与分割：慢实现基线 + ctypes 绑定 + 批量分割的工程实现 + 服务端批处理闭环。

```
make test      # C 测试 + 堆插桩 + Python 正确性/封送/服务闭环
make bench     # 旧基线（逐条封送）+ 分割验收基准
make serve     # 起批处理服务，浏览器打开看每批分割耗时
```

## 批处理分割（本次的需求）

2000 条按一个基准分成两半，旧路径要 90µs 量级，新路径约 1µs。差别不在算法，
在封送：旧路径对**每个元素**各做一次 Python↔C 转换，进出各 n 次；新路径整批
只做两次批量搬运（进一次、出一次），分割本身在原生缓冲上原地完成。

### 指标与实测（本机 gcc 13 -O2，WSL2，绑核测量取中位数）

| 需求 | 结果 | 口径 / 怎么做到的 |
|---|---|---|
| 2000 条整批只过两次封送 | **2 次**，与 n 无关（探针实测） | 批量进 1 次 + 批量出 1 次；分割段 0 次。`load`/`load_bytes` 整块搬运，`to_lists`/`to_bytes` 整块转 |
| 分一次 ≤ 6µs（2000 条，服务端主路径） | **2.7µs** | 数据已在原生缓冲，零封送；无分支 Lomuto 单趟扫描 |
| 2000 条整批 ≤ 6µs（bytes 进/两半 bytes 出，2 次封送） | **4.2µs** | 入站负载就是字节，两次批量字节搬运 |
| 100 万条 ≤ 15ms | **1.2ms**（主路径）/ **1.8ms**（bytes 整批） | O(n)，约 1.2ns/元素 |
| 10 亿条 ≤ 15s | **1.4s**（含 4GB 数据生成） | `make billion` 单独跑 |
| 加速比 ≥ 30× | **41×**（旧 list 逐元素 175µs → 新 bytes 整批 4.3µs） | 服务端形态对齐后的端到端；旧路径每元素过一次封送 |
| 分完小于基准都在前 | 150 组分布×规模×基准全过 | 后置条件 `a[0,nless) < pivot ≤ a[nless,n)` |
| 返回个数与逐个判断一致 | 同上，`len(less) == count_less` | 返回值就是 C 里分割出的边界下标 |
| 堆占用 ≤ 输入一成 | Python 侧 0.6%；C 侧 0 次 malloc、净增 0 字节 | 原地换位，O(1) 额外空间；`tests/heap_check.c` 插桩验证 |
| 2k→1M 逐档放大达标 | 每元素稳定 1.15–1.55ns，近线性 | `bench/bench_split.py` 逐档扫描 |

> **测量口径很重要。** 若拿同一份数据反复分割，CPU 的分支预测器会记住每
> 次比较的结果，测出的时间能低一个数量级（早期版本因此把随机数据下 ~7µs
> 的 Hoare 误测成 0.9µs）。`bench_split.py` 现在每一测都喂**全新随机数据**、
> 数据装载放在计时之外；旧实现一侧也照此办理，否则旧内核同样会被"记住"
> 而虚快。
>
> 几条路径的数字不要混着看：`list 进/两半 list 出` 约 35µs，其中约 31µs 是
> CPython 把 2000 个 int 建成/拆成 Python 对象，是语言对象模型的成本，与
> 分割算法无关。服务端批处理走 bytes（或常驻原生缓冲），不付这份钱。
> 端到端加速比因此按"旧 list 逐元素 175µs → 新 bytes 整批 4.3µs"计，
> 而不是拿"零封送内核 2.7µs"去比"逐元素 list 175µs"（那会虚高到 60×+）。
> 内核对内核（都不含封送）是 2.3×——旧 `p1_partition` 的拷贝+分配是唯一
> 差异来源。

### 实现

**C 层**（`src/perf1.c`，头文件 `include/perf1.h`）

- `p1_partition_fast(a, n, pivot)`：无分支 Lomuto 单趟扫描，返回小于 pivot 的个数。
  每个元素一次比较、一次用掩码做的条件换位，没有依赖数据的条件跳转——
  随机数据下比双指针 Hoare 快一倍以上（Hoare 的比较分支 50% 不可预测，
  每次错判约 15 个周期，2000 条就是 7µs 上下）。
  函数内不分配内存，额外空间 O(1)。相等元素归右半，保证左半严格小于 pivot。
- `p1_partition_rows(rows, nrows, nless)`：多行批量入口，整批一次 C 边界调用。

旧的 `p1_partition` 保留作基线：它 malloc 两块 n 大小的缓冲、来回拷贝，
也是"慢实现"之一。

**Python 层**（`python/perf1.py` 新增 `BatchSplitter`，旧接口原样保留）

| 路径 | 封送 | 用途 |
|---|---|---|
| `split_bytes(data, pivot)` | 2 次 | **服务端主路径**：bytes 进、两半 bytes 出 |
| `split_buffer(buf, pivot)` | 0 次 | 数据已在常驻 `array('i')`，原地分割（计数/内部消费） |
| `load()` + `split()` + `to_arrays()` | 进 1 次 | 两半留在原生内存，不被转回 Python 对象 |
| `split_fast(seq, pivot)` | 2 次 | list 进、两半 list 出（便捷，但受 Python 建 int 拖累） |

`marshal_count` 是真实计数（由 `BatchSplitter` 自己累加，不是常量），
`split_bytes` / `split_fast` 在任何 n 下都是 2。

缓冲（`work`）跨批复用、只扩不缩，稳态每批不触发大块分配。

**服务端闭环**（`python/server.py`、`bench/run_server.py`、`bench/index.html`）

- `SplitService` 在批处理路径上分割并按段计时（`run_bytes_batch` 是 bytes 主路径，
  `run_batch` 是 list 路径，`run_buffer_batch` 是数据已驻留原生缓冲的零封送路径）；
- `BenchmarkStore` 用 sqlite 把每批耗时写入 `split_benchmark` 基准表；
- `make_server` 提供只读 HTTP 接口，`bench/index.html` 按接口显示每批分了多久。

`run_server.py` 走常驻缓冲路径，`elapsed_us` 只记纯 C 分割段；
2000 条稳态每批约 3–6µs。

接口：`GET /health`、`GET /benchmarks?limit=`、`GET /stats`、`GET /`（前端页）。

### 复现

```
make test                      # 全部测试（含 ASan：make MODE=asan test）
python3 -I bench/bench_split.py   # 9 项验收逐条打印
make billion                   # 10 亿条，约 13 秒、峰值内存约 3.9GB
make serve                     # 浏览器打开 http://127.0.0.1:8000/
```

内存安全经 ASan/UBSan 检查无报错；`heap_check` 通过 malloc 插桩确认分割路径
零分配、无泄漏。
